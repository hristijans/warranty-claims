"""Run cases through the engine's `evaluate`, the same function live claims use."""

from collections.abc import Iterable
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from engine import (
    Escalation,
    FactType,
    NextQuestion,
    Recommendation,
    RuleSet,
    evaluate,
)

from .classify import Scored, classify
from .models import EvalCase


def _key(name: str) -> str:
    return " ".join(name.lower().split())


def _convert(fact_type: FactType, raw: Any) -> Any:
    match fact_type:
        case FactType.NUMBER:
            return Decimal(str(raw))
        case FactType.BOOLEAN:
            return raw if isinstance(raw, bool) else str(raw).lower() == "true"
        case FactType.DATE:
            return date.fromisoformat(str(raw))
        case FactType.MULTI_CHOICE:
            return frozenset(raw if isinstance(raw, list) else [str(raw)])
        case _:
            return str(raw)


def answers_for(rule_set: RuleSet, stored: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """Fact name -> value becomes fact id -> typed value. Names the Rule Set lacks are returned
    so a case that does not fit the policy says so instead of silently passing."""
    by_name = {_key(f.name): f for f in rule_set.facts}
    out: dict[str, Any] = {}
    unknown: list[str] = []
    for name, raw in stored.items():
        fact = by_name.get(_key(name))
        if fact is None:
            unknown.append(name)
            continue
        try:
            out[fact.id] = _convert(fact.type, raw)
        except (InvalidOperation, ValueError):
            unknown.append(name)
    return out, unknown


def run_case(rule_set: RuleSet, case: EvalCase) -> tuple[Scored, dict[str, Any]]:
    answers, unknown = answers_for(rule_set, dict(case.answers))
    decision = evaluate(rule_set, answers, case.as_of)
    detail: dict[str, Any] = {"unknown_facts": unknown}
    no_clause = False
    if isinstance(decision, Recommendation):
        actual = decision.outcome.value
        detail["clause"] = decision.source_clause.model_dump(mode="json")
        detail["deciding_rule_id"] = decision.deciding_rule_id
        no_clause = decision.source_clause is None
    elif isinstance(decision, Escalation):
        actual = "escalate"
        detail["reason"] = decision.reason.value
    else:
        assert isinstance(decision, NextQuestion)
        actual = "incomplete"
        detail["next_question"] = decision.question_id
    tags = list(case.tags)
    scored = Scored(
        key=case.key,
        version=case.version,
        tags=tuple(tags),
        expected=case.expected,
        actual=actual,
        classification=classify(case.expected, actual, tags),
        no_clause=no_clause,
    )
    return scored, detail


def run_all(
    rule_set: RuleSet, cases: Iterable[EvalCase]
) -> list[tuple[EvalCase, Scored, dict[str, Any]]]:
    return [(c, *run_case(rule_set, c)) for c in sorted(cases, key=lambda c: (c.key, c.version))]
