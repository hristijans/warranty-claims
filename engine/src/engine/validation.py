"""Structural validation of a Rule Set with typed, object-naming errors."""

from dataclasses import dataclass
from enum import StrEnum

from engine.schema import And, Comparison, Condition, InRange, Not, Or, RuleSet
from engine.version import RULESET_SCHEMA_VERSION


class ViolationCode(StrEnum):
    DUPLICATE_ID = "duplicate_id"
    DUPLICATE_ORDER = "duplicate_order"
    FACT_HAS_MULTIPLE_QUESTIONS = "fact_has_multiple_questions"
    QUESTION_UNKNOWN_FACT = "question_unknown_fact"
    TRIGGER_UNKNOWN_FACT = "trigger_unknown_fact"
    RULE_UNKNOWN_FACT = "rule_unknown_fact"
    TRIGGER_CYCLE = "trigger_cycle"
    UNSUPPORTED_SCHEMA_VERSION = "unsupported_schema_version"


@dataclass(frozen=True)
class Violation:
    code: ViolationCode
    object_kind: str
    object_id: str
    message: str


class RuleSetInvalid(Exception):
    def __init__(self, violations: list[Violation]) -> None:
        self.violations = violations
        super().__init__("; ".join(f"{v.code}: {v.object_kind} {v.object_id}" for v in violations))


def condition_fact_ids(condition: Condition) -> set[str]:
    match condition:
        case Comparison() | InRange():
            return {condition.fact_id}
        case And() | Or():
            found: set[str] = set()
            for operand in condition.operands:
                found |= condition_fact_ids(operand)
            return found
        case Not():
            return condition_fact_ids(condition.operand)
    raise AssertionError("unreachable")


def validate_rule_set(rule_set: RuleSet) -> None:
    violations: list[Violation] = []
    if rule_set.schema_version != RULESET_SCHEMA_VERSION:
        violations.append(
            Violation(
                ViolationCode.UNSUPPORTED_SCHEMA_VERSION,
                "rule_set",
                str(rule_set.schema_version),
                "schema version is not supported",
            )
        )

    fact_ids = {f.id for f in rule_set.facts}
    for kind, ids in (
        ("fact", [f.id for f in rule_set.facts]),
        ("question", [q.id for q in rule_set.questions]),
        ("rule", [r.id for r in rule_set.rules]),
    ):
        seen: set[str] = set()
        for object_id in ids:
            if object_id in seen:
                violations.append(
                    Violation(ViolationCode.DUPLICATE_ID, kind, object_id, "id is used twice")
                )
            seen.add(object_id)

    orders: dict[int, str] = {}
    by_fact: dict[str, str] = {}
    for q in rule_set.questions:
        if q.order in orders:
            violations.append(
                Violation(
                    ViolationCode.DUPLICATE_ORDER, "question", q.id, f"order {q.order} is reused"
                )
            )
        orders.setdefault(q.order, q.id)
        if q.fact_id not in fact_ids:
            violations.append(
                Violation(ViolationCode.QUESTION_UNKNOWN_FACT, "question", q.id, q.fact_id)
            )
        elif q.fact_id in by_fact:
            violations.append(
                Violation(
                    ViolationCode.FACT_HAS_MULTIPLE_QUESTIONS,
                    "question",
                    q.id,
                    f"fact {q.fact_id} is already targeted by {by_fact[q.fact_id]}",
                )
            )
        else:
            by_fact[q.fact_id] = q.id
        if q.trigger is not None:
            for missing in sorted(condition_fact_ids(q.trigger) - fact_ids):
                violations.append(
                    Violation(ViolationCode.TRIGGER_UNKNOWN_FACT, "question", q.id, missing)
                )

    for r in rule_set.rules:
        for missing in sorted(condition_fact_ids(r.condition) - fact_ids):
            violations.append(Violation(ViolationCode.RULE_UNKNOWN_FACT, "rule", r.id, missing))

    violations.extend(_cycles(rule_set, by_fact))
    if violations:
        raise RuleSetInvalid(violations)


def _cycles(rule_set: RuleSet, by_fact: dict[str, str]) -> list[Violation]:
    """A question depends on the questions that populate the facts its trigger reads."""
    deps: dict[str, set[str]] = {}
    for q in rule_set.questions:
        if q.trigger is None:
            deps[q.id] = set()
        else:
            deps[q.id] = {by_fact[f] for f in condition_fact_ids(q.trigger) if f in by_fact}
    found: list[Violation] = []
    state: dict[str, int] = {}  # 1 = on stack, 2 = done
    reported: set[str] = set()

    def visit(node: str, path: list[str]) -> None:
        state[node] = 1
        for nxt in sorted(deps.get(node, ())):
            if state.get(nxt) == 1:
                cycle = path[path.index(nxt) :] if nxt in path else [nxt]
                for member in cycle:
                    if member not in reported:
                        reported.add(member)
                        found.append(
                            Violation(
                                ViolationCode.TRIGGER_CYCLE,
                                "question",
                                member,
                                "triggers form a cycle",
                            )
                        )
            elif nxt not in state:
                visit(nxt, [*path, nxt])
        state[node] = 2

    for q in rule_set.questions:
        if q.id not in state:
            visit(q.id, [q.id])
    return found
