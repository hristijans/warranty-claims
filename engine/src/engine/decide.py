"""One decision function: the next Question, a Recommendation, or an Escalation.

Pure: no clock, I/O or randomness. The same Rule Set, Answers and `as_of` always give the same
result, whatever order the Rules, Questions or Answers are listed in.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum

from engine.conditions import Answers, Declined, Unknown, evaluate_condition
from engine.findings import find_range_findings
from engine.schema import Outcome, Rule, RuleSet, SourceClause
from engine.validation import condition_fact_ids
from engine.version import ENGINE_VERSION


class EscalationReason(StrEnum):
    GAP = "gap"
    CONFLICT = "conflict"
    UNRESOLVED_FACT = "unresolved_fact"
    MISSING_EVIDENCE = "missing_evidence"  # first produced in a later epic
    RULE = "rule"
    NO_SUPPORTING_CLAUSE = "no_supporting_clause"


@dataclass(frozen=True)
class NextQuestion:
    question_id: str
    fact_id: str
    as_of: date
    engine_version: str = ENGINE_VERSION


@dataclass(frozen=True)
class Recommendation:
    outcome: Outcome  # replace, repair or reject
    deciding_rule_id: str
    matching_rule_ids: tuple[str, ...]
    source_clause: SourceClause
    as_of: date
    engine_version: str = ENGINE_VERSION


@dataclass(frozen=True)
class Escalation:
    reason: EscalationReason
    rule_ids: tuple[str, ...]
    fact_ids: tuple[str, ...]
    as_of: date
    engine_version: str = ENGINE_VERSION


Decision = NextQuestion | Recommendation | Escalation


def _next_question(rule_set: RuleSet, answers: Answers, as_of: date) -> NextQuestion | None:
    facts = {f.id: f for f in rule_set.facts}
    for question in sorted(rule_set.questions, key=lambda q: (q.order, q.id)):
        if question.fact_id in answers:  # answered, or declined
            continue
        if (
            question.trigger is not None
            and evaluate_condition(question.trigger, answers, facts) is not True
        ):
            continue
        return NextQuestion(question.id, question.fact_id, as_of)
    return None


def _open_facts(rule: Rule, answers: Answers) -> set[str]:
    """Facts a Rule reads that have no usable answer."""
    return {f for f in condition_fact_ids(rule.condition) if answers.get(f, Declined) is Declined}


def evaluate(rule_set: RuleSet, answers: Answers, as_of: date) -> Decision:
    asked = _next_question(rule_set, answers, as_of)
    if asked is not None:
        return asked

    facts = {f.id: f for f in rule_set.facts}
    true_rules: list[Rule] = []
    unknown_rules: list[Rule] = []
    for rule in rule_set.rules:
        verdict = evaluate_condition(rule.condition, answers, facts)
        if verdict is True:
            true_rules.append(rule)
        elif verdict is Unknown:
            unknown_rules.append(rule)

    def unresolved(rules: list[Rule]) -> Escalation:
        fact_ids = sorted(set().union(*(_open_facts(r, answers) for r in rules)))
        return Escalation(
            EscalationReason.UNRESOLVED_FACT,
            tuple(sorted(r.id for r in rules)),
            tuple(fact_ids),
            as_of,
        )

    if true_rules:
        best = max(r.priority for r in true_rules)
        blocking = [r for r in unknown_rules if r.priority >= best]
        if blocking:
            return unresolved(blocking)
        top = sorted((r for r in true_rules if r.priority == best), key=lambda r: r.id)
        outcomes = {r.outcome for r in top}
        if len(outcomes) > 1:
            return Escalation(EscalationReason.CONFLICT, tuple(r.id for r in top), (), as_of)
        if top[0].outcome is Outcome.ESCALATE:
            return Escalation(EscalationReason.RULE, tuple(r.id for r in top), (), as_of)
        return Recommendation(
            outcome=top[0].outcome,
            deciding_rule_id=top[0].id,
            matching_rule_ids=tuple(sorted(r.id for r in true_rules)),
            source_clause=top[0].source_clause,
            as_of=as_of,
        )

    if unknown_rules:
        return unresolved(unknown_rules)

    for finding in find_range_findings(rule_set):
        value = answers.get(finding.fact_id)
        if (
            finding.kind == "gap"
            and isinstance(value, Decimal)
            and finding.interval.contains(value)
        ):
            return Escalation(
                EscalationReason.GAP, tuple(finding.rule_ids), (finding.fact_id,), as_of
            )
    return Escalation(EscalationReason.NO_SUPPORTING_CLAUSE, (), (), as_of)
