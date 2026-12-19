"""Rule Set editing logic over the engine's models. No database access."""

import unicodedata
from dataclasses import dataclass
from typing import Any

from pydantic import ValidationError

from commands.errors import CommandError, ErrorCode, InUseDetails, validation_error
from engine import (
    And,
    Comparison,
    Condition,
    Fact,
    FactType,
    Includes,
    InRange,
    Interval,
    Not,
    NumberValue,
    OneOf,
    Or,
    Question,
    RuleSet,
    RuleSetInvalid,
    ViolationCode,
    canonical_decimal,
    validate_rule_set,
)

MAX_NAME = 100
MAX_UNIT = 20
MIN_OPTIONS, MAX_OPTIONS = 2, 50
AUTHORABLE_TYPES = {
    FactType.BOOLEAN,
    FactType.NUMBER,
    FactType.CHOICE,
    FactType.MULTI_CHOICE,
    FactType.TEXT,
    FactType.FILE,
}
Term = Comparison | InRange | OneOf | Includes


def load(raw: dict[str, Any]) -> RuleSet:
    try:
        return RuleSet.model_validate(raw)
    except ValidationError:
        raise validation_error("The stored rule set is not valid") from None


def dump(rule_set: RuleSet) -> dict[str, Any]:
    return rule_set.model_dump(mode="json")


_CAUSES = {
    ViolationCode.TRIGGER_CYCLE: "This trigger creates a cycle through other questions",
    ViolationCode.TRIGGER_UNKNOWN_FACT: "The trigger uses a fact that does not exist",
    ViolationCode.RULE_UNKNOWN_FACT: "The condition uses a fact that does not exist",
    ViolationCode.FACT_HAS_MULTIPLE_QUESTIONS: "Another question already asks this fact",
    ViolationCode.TERM_TYPE_MISMATCH: "A term does not fit the type of its fact",
    ViolationCode.UNKNOWN_OPTION: "A term uses an option the fact does not have",
    ViolationCode.UNTRUSTED_FACT_IN_CONDITION: "Free text and file facts cannot be used here",
}


def check(rule_set: RuleSet) -> None:
    try:
        validate_rule_set(rule_set)
    except RuleSetInvalid as exc:
        first = exc.violations[0]
        cause = _CAUSES.get(first.code)
        message = f"{cause} ({first.message})" if cause and first.message else cause
        raise validation_error(message or first.message or str(exc)) from None


def first_error(exc: ValidationError) -> str:
    return str(exc.errors()[0].get("msg", "Invalid")).removeprefix("Value error, ")


def leaf_terms(condition: Condition) -> list[Term]:
    match condition:
        case And() | Or():
            return [t for operand in condition.operands for t in leaf_terms(operand)]
        case Not():
            return leaf_terms(condition.operand)
    return [condition]


def require_flat(condition: Condition) -> None:
    """The Epic 2 editor writes one group of terms; each term may be negated."""
    if not isinstance(condition, And | Or):
        raise validation_error("Choose all of or any of", "condition")
    for operand in condition.operands:
        inner = operand.operand if isinstance(operand, Not) else operand
        if isinstance(inner, And | Or | Not):
            raise validation_error("Nested groups are not supported", "condition")


def fact_name_key(name: str) -> str:
    return unicodedata.normalize("NFKC", name).strip().casefold()


def build_fact(
    fact_id: str,
    name: str,
    kind: FactType,
    unit: str | None,
    valid_range: Interval | None,
    options: list[str],
) -> Fact:
    name = name.strip()
    if not name:
        raise validation_error("Name is required", "name")
    if len(name) > MAX_NAME:
        raise validation_error(f"Name is at most {MAX_NAME} characters", "name")
    if kind not in AUTHORABLE_TYPES:
        raise validation_error("This type cannot be authored", "type")
    unit = (unit or "").strip() or None
    cleaned = [o.strip() for o in options]
    if kind is FactType.NUMBER:
        if valid_range is None or valid_range.lower is None or valid_range.upper is None:
            raise validation_error("Enter both ends of the valid range", "valid_range")
        if not valid_range.lower < valid_range.upper:
            raise validation_error("The lower bound must be below the upper bound", "valid_range")
        if unit and len(unit) > MAX_UNIT:
            raise validation_error(f"Unit is at most {MAX_UNIT} characters", "unit")
        if cleaned:
            raise validation_error("Only choice facts have options", "options")
    else:
        unit, valid_range = None, None
    if kind in (FactType.CHOICE, FactType.MULTI_CHOICE):
        if any(not o for o in cleaned):
            raise validation_error("Option labels cannot be empty", "options")
        if not MIN_OPTIONS <= len(cleaned) <= MAX_OPTIONS:
            raise validation_error(f"Enter {MIN_OPTIONS} to {MAX_OPTIONS} options", "options")
        if len({fact_name_key(o) for o in cleaned}) != len(cleaned):
            raise validation_error("Option labels must be unique", "options")
    elif cleaned and kind is not FactType.NUMBER:
        raise validation_error("Only choice facts have options", "options")
    try:
        return Fact(
            id=fact_id,
            name=name,
            type=kind,
            unit=unit,
            valid_range=valid_range,
            options=tuple(cleaned),
        )
    except ValidationError as exc:
        raise validation_error(first_error(exc)) from None


def check_unique_name(facts: tuple[Fact, ...], fact: Fact) -> None:
    key = fact_name_key(fact.name)
    if any(f.id != fact.id and fact_name_key(f.name) == key for f in facts):
        raise validation_error("A fact with this name already exists", "name")


@dataclass(frozen=True)
class Usage:
    rules: int
    questions: int

    @property
    def total(self) -> int:
        return self.rules + self.questions


def _uses(condition: Condition | None, fact_id: str) -> list[Term]:
    return [] if condition is None else [t for t in leaf_terms(condition) if t.fact_id == fact_id]


def usage(rule_set: RuleSet, fact_id: str) -> Usage:
    rules = sum(1 for r in rule_set.rules if _uses(r.condition, fact_id))
    questions = sum(
        1 for q in rule_set.questions if q.fact_id == fact_id or _uses(q.trigger, fact_id)
    )
    return Usage(rules, questions)


def in_use(count: int, hint: str = "") -> CommandError:
    return CommandError(
        ErrorCode.IN_USE,
        f"In use by {count} rules and questions{hint}",
        InUseDetails(count=count, things="rules and questions"),
    )


def check_fact_edit(rule_set: RuleSet, old: Fact, new: Fact) -> None:
    """A fact that Rules or Questions rely on cannot change under them."""
    used = usage(rule_set, old.id)
    if (new.type is not old.type or new.unit != old.unit) and used.total:
        raise in_use(used.total)
    removed = set(old.options) - set(new.options)
    if removed:
        users = {
            r.id
            for r in rule_set.rules
            for t in _uses(r.condition, old.id)
            if isinstance(t, OneOf | Includes) and removed & set(t.options)
        } | {
            q.id
            for q in rule_set.questions
            for t in _uses(q.trigger, old.id)
            if isinstance(t, OneOf | Includes) and removed & set(t.options)
        }
        if users:
            raise in_use(len(users))
    if new.valid_range is not None and new.valid_range != old.valid_range:
        # Only terms the edit newly pushes out of range count; older, wider terms stay accepted.
        outside: set[str] = set()
        for owner, condition in [(r.id, r.condition) for r in rule_set.rules] + [
            (q.id, q.trigger) for q in rule_set.questions
        ]:
            for t in _uses(condition, old.id):
                if _outside(t, new.valid_range) and not (
                    old.valid_range is not None and _outside(t, old.valid_range)
                ):
                    outside.add(owner)
        if outside:
            raise in_use(len(outside))


def _outside(term: Term, valid: Interval) -> bool:
    if isinstance(term, InRange):
        return not term.interval.overlaps(valid)
    if isinstance(term, Comparison) and isinstance(term.value, NumberValue):
        return not valid.contains(term.value.value)
    return False


def check_rule_terms(rule_set: RuleSet, condition: Condition) -> None:
    """Range terms must overlap the fact's valid range; partial overlap is clipped in analysis."""
    facts = {f.id: f for f in rule_set.facts}
    for term in leaf_terms(condition):
        fact = facts.get(term.fact_id)
        if fact is None:
            raise validation_error("Choose a fact that exists", "condition")
        if isinstance(term, InRange) and fact.valid_range is not None:
            if not term.interval.overlaps(fact.valid_range):
                raise validation_error(
                    f"The range lies outside the valid range of {fact.name}", "condition"
                )


def _num(value: Any, unit: str | None) -> str:
    return canonical_decimal(value) + (f" {unit}" if unit else "")


_OPS = {
    "lt": "is less than",
    "le": "is at most",
    "gt": "is greater than",
    "ge": "is at least",
    "eq": "equals",
    "ne": "does not equal",
}


def _term_text(term: Term, facts: dict[str, Fact]) -> str:
    fact = facts.get(term.fact_id)
    name = fact.name if fact else term.fact_id
    unit = fact.unit if fact else None
    if isinstance(term, Comparison):
        if term.value.type == "boolean":
            answer = "Yes" if term.value.value else "No"
            return f"{name} is {answer}" if term.op == "eq" else f"{name} is not {answer}"
        if term.value.type == "number":
            return f"{name} {_OPS[term.op]} {_num(term.value.value, unit)}"
        return f"{name} {_OPS[term.op]} {term.value.value}"
    if isinstance(term, InRange):
        i = term.interval
        parts = []
        if i.lower is not None:
            parts.append(
                f"{'at least' if i.lower_closed else 'above'} {canonical_decimal(i.lower)}"
            )
        if i.upper is not None:
            parts.append(f"{'at most' if i.upper_closed else 'below'} {_num(i.upper, unit)}")
        if i.upper is None and parts and unit:
            parts[-1] += f" {unit}"
        return f"{name} is {' and '.join(parts) if parts else 'any value'}"
    verb = "is" if isinstance(term, OneOf) else "includes"
    return f"{name} {verb} {' or '.join(term.options)}"


def summarize(rule_set: RuleSet, condition: Condition) -> str:
    facts = {f.id: f for f in rule_set.facts}

    def walk(node: Condition) -> str:
        if isinstance(node, And | Or):
            lead = "All of" if isinstance(node, And) else "Any of"
            return f"{lead}: " + "; ".join(walk(o) for o in node.operands)
        if isinstance(node, Not):
            return f"not ({walk(node.operand)})"
        return _term_text(node, facts)

    return walk(condition)


ANSWER_TYPES = {
    FactType.BOOLEAN: "yes_no",
    FactType.NUMBER: "numeric",
    FactType.CHOICE: "select",
    FactType.MULTI_CHOICE: "multi_select",
    FactType.TEXT: "free_text",
    FactType.DATE: "free_text",
    FactType.FILE: "file_upload",
}
MAX_QUESTION_TEXT = 300


def clean_question_text(text: str) -> str:
    text = text.strip()
    if not text:
        raise validation_error("Question text is required", "text")
    if len(text) > MAX_QUESTION_TEXT:
        raise validation_error(f"Question text is at most {MAX_QUESTION_TEXT} characters", "text")
    return text


def check_trigger(rule_set: RuleSet, fact_id: str, trigger: Condition | None) -> None:
    if trigger is None:
        return
    try:
        require_flat(trigger)
        check_rule_terms(rule_set, trigger)
    except CommandError as exc:
        raise validation_error(exc.message, "trigger") from None
    if any(t.fact_id == fact_id for t in leaf_terms(trigger)):
        raise validation_error("A trigger cannot use the question's own fact", "trigger")


def questions_ordered(rule_set: RuleSet) -> list[Question]:
    return sorted(rule_set.questions, key=lambda q: q.order)


def dependents(rule_set: RuleSet, question: Question) -> int:
    """Other questions whose trigger reads the fact this question populates."""
    return sum(
        1 for q in rule_set.questions if q.id != question.id and _uses(q.trigger, question.fact_id)
    )
