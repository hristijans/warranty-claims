"""Answering: turn stored answers into engine input, validate a value, persist an evaluation."""

import hashlib
import json
import re
from decimal import Decimal, InvalidOperation
from typing import Any

from django.utils import timezone

from commands.errors import validation_error
from commands.rulesets import load_rule_set
from commands.service import CommandContext
from engine import (
    Decision,
    Escalation,
    Fact,
    FactType,
    NextQuestion,
    Question,
    Recommendation,
    RuleSet,
    evaluate,
    evaluate_condition,
)

from .models import Answer, Claim, ClaimPhoto, Evaluation, Inspection, Proposal

SUPPORTED = {
    FactType.BOOLEAN,
    FactType.NUMBER,
    FactType.CHOICE,
    FactType.MULTI_CHOICE,
    FactType.TEXT,
}
MAX_TEXT = 500
_DECIMAL = re.compile(r"-?[0-9]{1,30}(\.[0-9]{1,30})?", re.ASCII)


def rule_set_of(claim: Claim) -> RuleSet:
    return load_rule_set(claim.policy_version.rule_set)


def current_answers(inspection: Inspection) -> list[Answer]:
    return list(inspection.answers.filter(superseded_at__isnull=True).order_by("seq"))


def engine_value(fact: Fact, stored: Any) -> Any:
    if fact.type is FactType.NUMBER:
        return Decimal(stored)
    if fact.type is FactType.MULTI_CHOICE:
        return frozenset(stored)
    return stored


def engine_answers(rule_set: RuleSet, answers: list[Answer]) -> dict[str, Any]:
    facts = {f.id: f for f in rule_set.facts}
    return {
        a.fact_id: engine_value(facts[a.fact_id], a.value) for a in answers if a.fact_id in facts
    }


def decide(claim: Claim, rule_set: RuleSet, answers: list[Answer]) -> Decision:
    return evaluate(rule_set, engine_answers(rule_set, answers), claim.as_of_date)


def _bound(value: Decimal | None) -> str:
    return "" if value is None else str(value)


def range_message(fact: Fact) -> str:
    unit = f" {fact.unit}" if fact.unit else ""
    interval = fact.valid_range
    assert interval is not None
    low, high = _bound(interval.lower), _bound(interval.upper)
    if low and high:
        return f"Enter a value between {low} and {high}{unit}."
    if low:
        return f"Enter a value above {low}{unit}."
    return f"Enter a value below {high}{unit}."


def take_file(raw: Any, user: Any) -> ClaimPhoto:
    """The uploaded image an answer points at: the technician's own, unused and still live."""
    number = (
        int(raw)
        if isinstance(raw, str) and raw.isascii() and raw.isdigit() and len(raw) <= 18
        else None
    )
    photo = (
        ClaimPhoto.objects.select_for_update()
        .filter(
            pk=number,
            owner=user,
            claim__isnull=True,
            inspection__isnull=True,
            detached_at__isnull=True,
        )
        .first()
        if number
        else None
    )
    if photo is None:
        raise validation_error("The file is no longer available. Upload it again.", "value")
    found: ClaimPhoto = photo
    return found


def clean_value(fact: Fact, raw: Any) -> Any:
    """The value to store, or a Validation error naming the field. Code decides, never the UI."""
    if fact.type is FactType.BOOLEAN:
        if not isinstance(raw, bool):
            raise validation_error("Choose Yes or No.", "value")
        return raw
    if fact.type is FactType.NUMBER:
        text = raw.strip() if isinstance(raw, str) else ""
        if not _DECIMAL.fullmatch(text):
            raise validation_error(range_message(fact), "value")
        try:
            number = Decimal(text)
        except InvalidOperation:
            raise validation_error(range_message(fact), "value") from None
        if fact.valid_range is None or not fact.valid_range.contains(number):
            raise validation_error(range_message(fact), "value")
        return str(number)
    if fact.type is FactType.TEXT:
        # Customer words: kept exactly as typed (trimmed) and never read by a Rule.
        text = raw.strip() if isinstance(raw, str) else ""
        if not text or "\x00" in text:
            raise validation_error("Enter an answer.", "value")
        if len(text) > MAX_TEXT:
            raise validation_error(f"Keep the answer to {MAX_TEXT} characters or fewer.", "value")
        return text
    if fact.type is FactType.CHOICE:
        if not isinstance(raw, str) or raw not in fact.options:
            raise validation_error("Choose one of the listed options.", "value")
        return raw
    if fact.type is FactType.MULTI_CHOICE:
        if not isinstance(raw, list) or not raw:
            raise validation_error("Choose at least one option.", "value")
        if any(not isinstance(o, str) for o in raw) or len(set(raw)) != len(raw):
            raise validation_error("Each option can be chosen only once.", "value")
        if any(o not in fact.options for o in raw):
            raise validation_error("Choose from the listed options.", "value")
        return [o for o in fact.options if o in raw]  # stored in the fact's own order
    raise validation_error("This kind of question cannot be answered here yet.", "value")


def persist_evaluation(
    inspection: Inspection, claim: Claim, decision: Decision, answer_seq: int
) -> Evaluation:
    Evaluation.objects.filter(inspection=inspection, superseded_at__isnull=True).update(
        superseded_at=timezone.now()
    )
    kind, outcome = "", ""
    clause: dict[str, Any] | None = None
    detail: dict[str, Any] = {}
    if isinstance(decision, NextQuestion):
        kind, detail = "next_question", {"question_id": decision.question_id}
    elif isinstance(decision, Recommendation):
        kind, outcome = "recommendation", str(decision.outcome)
        clause = decision.source_clause.model_dump(mode="json")
        detail = {
            "deciding_rule_id": decision.deciding_rule_id,
            "matching_rule_ids": list(decision.matching_rule_ids),
        }
    else:
        assert isinstance(decision, Escalation)
        kind = "escalation"
        detail = {
            "reason": str(decision.reason),
            "rule_ids": list(decision.rule_ids),
            "fact_ids": list(decision.fact_ids),
        }
    made: Evaluation = Evaluation.objects.create(
        inspection=inspection,
        claim=claim,
        answer_seq=answer_seq,
        policy_version_id=claim.policy_version_id,
        engine_version=decision.engine_version,
        as_of=decision.as_of,
        kind=kind,
        outcome=outcome,
        clause=clause,
        detail=detail,
    )
    return made


def question_of(rule_set: RuleSet, question_id: str) -> Question | None:
    return next((q for q in rule_set.questions if q.id == question_id), None)


def prune(rule_set: RuleSet, answers: list[Answer]) -> tuple[list[Answer], list[Answer]]:
    """Split answers into those that still apply and those whose question no longer does.

    A question applies when it has no trigger or its trigger is True over the other answers, so
    changing one answer can drop the answers that were only asked because of it (and theirs).
    """
    facts = {f.id: f for f in rule_set.facts}
    kept = list(answers)
    dropped: list[Answer] = []
    changed = True
    while changed:
        changed = False
        values = engine_answers(rule_set, kept)
        for answer in kept:
            question = question_of(rule_set, answer.question_id)
            if question is None or question.trigger is None:
                continue
            if evaluate_condition(question.trigger, values, facts) is not True:
                kept.remove(answer)
                dropped.append(answer)
                changed = True
                break
    return kept, dropped


def value_hash(value: Any) -> str:
    """Hash of the normalized value: what the Technician confirms is exactly what was stored."""
    canonical = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode()).hexdigest()


def expire_pending(inspection: Inspection) -> None:
    """Chat Proposals that were never confirmed stop being confirmable."""
    Proposal.objects.filter(
        inspection=inspection, confirmed_at__isnull=True, expired_at__isnull=True
    ).update(expired_at=timezone.now())


def commit_answer(
    ctx: CommandContext,
    inspection: Inspection,
    claim: Claim,
    rule_set: RuleSet,
    answers: list[Answer],
    proposal: Proposal,
    file: ClaimPhoto | None = None,
) -> Answer:
    """The one commit path: a Proposal becomes the next Answer, then the engine re-evaluates.

    Used by the form (which creates and confirms in one step) and by chat confirmation.
    """
    if proposal.confirmed_at is None:
        proposal.confirmed_at = timezone.now()
        proposal.save(update_fields=["confirmed_at"])
    inspection.answer_seq += 1
    inspection.save(update_fields=["answer_seq"])
    answer: Answer = Answer.objects.create(
        inspection=inspection,
        proposal=proposal,
        question_id=proposal.question_id,
        fact_id=proposal.fact_id,
        value=proposal.value,
        seq=inspection.answer_seq,
    )
    if file is not None:
        file.inspection = inspection
        file.save(update_fields=["inspection"])
    expire_pending(inspection)
    after = decide(claim, rule_set, [*answers, answer])
    persist_evaluation(inspection, claim, after, inspection.answer_seq)
    # Ids and counters only: no answer text beyond the fact id.
    ctx.audit(
        target_type="inspection",
        target_id=str(inspection.pk),
        before={"answer_seq": inspection.answer_seq - 1},
        after={
            "answer_seq": inspection.answer_seq,
            "answer_id": str(answer.pk),
            "fact_id": proposal.fact_id,
            **({"file_id": str(file.pk)} if file else {}),
            **({"proposal_id": str(proposal.pk)} if proposal.source == "chat" else {}),
        },
    )
    return answer
