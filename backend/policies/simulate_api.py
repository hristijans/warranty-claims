"""Simulate a policy version: run the engine over sample answers. A read; it writes nothing."""

import datetime
from typing import Any, Literal

from django.http import HttpRequest, HttpResponse
from ninja import Router, Schema

from claims.answering import clean_value, engine_value
from claims.api import shop_today
from claims.clause_lookup import QuotedClauseOut, clause_list
from commands.errors import CommandError, ErrorCode, ErrorEnvelope, FieldError, validation_error
from commands.rulesets import StoredRuleSetUnusable, load_rule_set
from commands.service import error_response
from engine import (
    Declined,
    Escalation,
    FactType,
    NextQuestion,
    Recommendation,
    RuleSet,
    RuleSetInvalid,
    evaluate,
    validate_rule_set,
)

from . import editor

router = Router()


class SimulateIn(Schema):
    answers: dict[str, Any] = {}
    as_of: datetime.date | None = None


class SimulationOut(Schema):
    as_of: datetime.date
    engine_version: str
    kind: Literal["next_question", "recommendation", "escalation"]
    question_id: str | None = None
    question_text: str | None = None
    fact_id: str | None = None
    outcome: str | None = None
    deciding_rule_id: str | None = None
    matching_rule_ids: list[str] | None = None
    clause: QuotedClauseOut | None = None
    reason: str | None = None
    rule_ids: list[str] | None = None
    fact_ids: list[str] | None = None


class SimulationEnvelope(Schema):
    ok: Literal[True] = True
    result: SimulationOut


def _usable(stored: Any) -> RuleSet:
    try:
        rule_set = load_rule_set(stored)
        validate_rule_set(rule_set)
    except RuleSetInvalid as exc:
        raise CommandError(
            ErrorCode.VALIDATION,
            "The Rule Set is not valid.",
            [
                FieldError(field=f"{v.object_kind}.{v.object_id}", message=f"{v.code}: {v.message}")
                for v in exc.violations
            ],
        ) from None
    except StoredRuleSetUnusable as exc:
        raise validation_error(f"The Rule Set cannot be used ({exc}).") from None
    return rule_set


def _answers(rule_set: RuleSet, given: dict[str, Any]) -> dict[str, Any]:
    """Engine answers from the sample, each checked by the same code live answering uses."""
    facts = {f.id: f for f in rule_set.facts}
    engine: dict[str, Any] = {}
    for fact_id in sorted(given):
        raw = given[fact_id]
        field = f"answers.{fact_id}"
        fact = facts.get(fact_id)
        if fact is None:
            raise validation_error(f"{fact_id}: this Fact does not exist.", field)
        if isinstance(raw, dict):
            if set(raw) != {"declined"} or raw["declined"] is not True:
                raise validation_error(f'{fact.name}: use only {{"declined": true}}.', field)
            engine[fact_id] = Declined
            continue
        if fact.type is FactType.FILE:
            raise validation_error(f"{fact.name}: a file can only be declined.", field)
        try:
            stored = clean_value(fact, raw)
        except CommandError as error:
            raise validation_error(f"{fact.name}: {error.message}", field) from None
        engine[fact_id] = engine_value(fact, stored)
    return engine


def _clause(upload: Any, recommendation: Recommendation) -> QuotedClauseOut | None:
    ref = recommendation.source_clause
    clauses, spans = clause_list(upload)
    clause_id = spans.get((ref.char_start, ref.char_end))
    if ref.document_id != str(upload.pk) or clause_id is None:
        return None
    return next((c for c in clauses if c.id == clause_id), None)


def _out(rule_set: RuleSet, upload: Any, decision: Any) -> SimulationOut:
    base: dict[str, Any] = {"as_of": decision.as_of, "engine_version": decision.engine_version}
    if isinstance(decision, NextQuestion):
        question = next(q for q in rule_set.questions if q.id == decision.question_id)
        return SimulationOut(
            kind="next_question",
            question_id=question.id,
            question_text=question.text,
            fact_id=decision.fact_id,
            **base,
        )
    if isinstance(decision, Recommendation):
        return SimulationOut(
            kind="recommendation",
            outcome=str(decision.outcome),
            deciding_rule_id=decision.deciding_rule_id,
            matching_rule_ids=list(decision.matching_rule_ids),
            clause=_clause(upload, decision),
            **base,
        )
    assert isinstance(decision, Escalation)
    return SimulationOut(
        kind="escalation",
        reason=str(decision.reason),
        rule_ids=list(decision.rule_ids),
        fact_ids=list(decision.fact_ids),
        **base,
    )


@router.post(
    "/policy-uploads/{upload_id}/simulate",
    response={200: SimulationEnvelope, 403: ErrorEnvelope, 422: ErrorEnvelope},
    auth=editor.admin,
)
def simulate(request: HttpRequest, upload_id: str, payload: SimulateIn) -> HttpResponse | Any:
    """Not a command: no idempotency key, no audit, no rows written."""
    try:
        upload, _attempt, version = editor.ready_rule_set(upload_id)
        rule_set = _usable(version.rule_set)
        answers = _answers(rule_set, payload.answers)
        as_of = payload.as_of or shop_today()
        decision = evaluate(rule_set, answers, as_of)
        return {"ok": True, "result": _out(rule_set, upload, decision)}
    except CommandError as error:
        return error_response(error)
