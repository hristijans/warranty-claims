"""Three-valued evaluation of a condition over typed answers. Pure: no clock, I/O or randomness."""

from collections.abc import Mapping
from datetime import date
from decimal import Decimal
from enum import Enum
from typing import Final

from engine.schema import (
    And,
    BooleanValue,
    Comparison,
    Condition,
    DateValue,
    Fact,
    FactType,
    Includes,
    InRange,
    Not,
    NumberValue,
    OneOf,
    Or,
)


class _Unknown(Enum):
    UNKNOWN = "unknown"

    def __repr__(self) -> str:
        return "Unknown"


Unknown: Final = _Unknown.UNKNOWN
Truth = bool | _Unknown


class _Declined(Enum):
    DECLINED = "declined"

    def __repr__(self) -> str:
        return "Declined"


Declined: Final = _Declined.DECLINED

# A multi-choice answer is a frozenset of options; every other answer is one scalar.
AnswerValue = Decimal | bool | date | str | frozenset[str]
Answers = Mapping[str, AnswerValue | _Declined]


class InvalidAnswer(Exception):
    """An answer the caller should have rejected before the engine ran."""

    def __init__(self, fact_id: str, message: str) -> None:
        self.fact_id = fact_id
        super().__init__(f"{fact_id}: {message}")


class UntrustedFactInCondition(Exception):
    """Free-text and file facts never appear in a condition."""

    def __init__(self, fact_id: str) -> None:
        self.fact_id = fact_id
        super().__init__(f"{fact_id}: free text and file facts cannot be used in a condition")


def _answer(node: Condition, answers: Answers, facts: Mapping[str, Fact]) -> AnswerValue | None:
    """The validated answer for a term's fact, or None when it is unanswered or declined."""
    fact_id = node.fact_id  # type: ignore[union-attr]
    fact = facts.get(fact_id)
    if fact is not None and fact.type in (FactType.TEXT, FactType.FILE):
        raise UntrustedFactInCondition(fact_id)
    value = answers.get(fact_id)
    if value is None or value is Declined:
        return None
    assert not isinstance(value, _Declined)
    if fact is not None:
        _validate(fact, value)
    return value


def _validate(fact: Fact, value: AnswerValue) -> None:
    match fact.type:
        case FactType.NUMBER:
            if isinstance(value, bool) or not isinstance(value, Decimal):
                raise InvalidAnswer(fact.id, "a number answer must be a Decimal")
            if not value.is_finite():
                raise InvalidAnswer(fact.id, "a number answer must be finite")
            if fact.valid_range is not None and not fact.valid_range.contains(value):
                raise InvalidAnswer(fact.id, "the number is outside the valid range")
        case FactType.BOOLEAN:
            if not isinstance(value, bool):
                raise InvalidAnswer(fact.id, "a yes/no answer must be a bool")
        case FactType.DATE:
            if not isinstance(value, date) or isinstance(value, bool):
                raise InvalidAnswer(fact.id, "a date answer must be a date")
        case FactType.CHOICE:
            if not isinstance(value, str) or value not in fact.options:
                raise InvalidAnswer(fact.id, "the answer is not one of the options")
        case FactType.MULTI_CHOICE:
            if not isinstance(value, frozenset) or not value <= set(fact.options):
                raise InvalidAnswer(fact.id, "the answer is not a set of the options")
        case _:
            raise UntrustedFactInCondition(fact.id)


_COMPARE = {
    "eq": lambda a, b: a == b,
    "ne": lambda a, b: a != b,
    "lt": lambda a, b: a < b,
    "le": lambda a, b: a <= b,
    "gt": lambda a, b: a > b,
    "ge": lambda a, b: a >= b,
}


def _term(node: Condition, answers: Answers, facts: Mapping[str, Fact]) -> Truth:
    answer = _answer(node, answers, facts)
    if answer is None:
        return Unknown
    match node:
        case Comparison():
            wanted = node.value
            if isinstance(wanted, NumberValue):
                if isinstance(answer, bool) or not isinstance(answer, Decimal):
                    raise InvalidAnswer(node.fact_id, "a number answer must be a Decimal")
                return bool(_COMPARE[node.op](answer, wanted.value))
            if isinstance(wanted, BooleanValue):
                if not isinstance(answer, bool):
                    raise InvalidAnswer(node.fact_id, "a yes/no answer must be a bool")
                return bool(_COMPARE[node.op](answer, wanted.value))
            if isinstance(wanted, DateValue):
                if not isinstance(answer, date):
                    raise InvalidAnswer(node.fact_id, "a date answer must be a date")
                return bool(_COMPARE[node.op](answer, wanted.value))
            raise UntrustedFactInCondition(node.fact_id)
        case InRange():
            if isinstance(answer, bool) or not isinstance(answer, Decimal):
                raise InvalidAnswer(node.fact_id, "a number answer must be a Decimal")
            return node.interval.contains(answer)
        case OneOf():
            if not isinstance(answer, str):
                raise InvalidAnswer(node.fact_id, "a choice answer must be text")
            return answer in node.options
        case Includes():
            if not isinstance(answer, frozenset):
                raise InvalidAnswer(node.fact_id, "a multi-choice answer must be a set")
            return any(option in answer for option in node.options)
    raise AssertionError("unreachable")


def and_(values: list[Truth]) -> Truth:
    if any(v is False for v in values):
        return False
    return Unknown if any(v is Unknown for v in values) else True


def or_(values: list[Truth]) -> Truth:
    if any(v is True for v in values):
        return True
    return Unknown if any(v is Unknown for v in values) else False


def not_(value: Truth) -> Truth:
    return Unknown if value is Unknown else not value


def evaluate_condition(
    condition: Condition,
    answers: Answers,
    facts: Mapping[str, Fact] | None = None,
) -> Truth:
    """True, False or Unknown. An unanswered or declined fact makes its term Unknown.

    Every operand is evaluated (no short circuit), so an invalid answer always raises.
    """
    known: Mapping[str, Fact] = facts or {}
    match condition:
        case And():
            return and_([evaluate_condition(o, answers, known) for o in condition.operands])
        case Or():
            return or_([evaluate_condition(o, answers, known) for o in condition.operands])
        case Not():
            return not_(evaluate_condition(condition.operand, answers, known))
        case _:
            return _term(condition, answers, known)
