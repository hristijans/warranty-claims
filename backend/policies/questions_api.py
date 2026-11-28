"""Questions of a draft Policy Version's Rule Set."""

import uuid
from typing import Any, Literal

from django.http import HttpRequest, HttpResponse
from ninja import Router, Schema
from pydantic import ValidationError

from commands.errors import CommandError, ErrorCode, InUseDetails, validation_error
from commands.service import CommandContext, register_command, run_command
from engine import Condition, Question, RuleSet, content_hash

from . import editor
from . import ruleset as logic
from .editor import ERRORS, IdempotencyKey, RuleSetEnvelope, RuleSetOut
from .models import ReviewMark, UploadAttempt, WorklistItem

router = Router()

QUESTION_CREATE = register_command("question.create")
QUESTION_UPDATE = register_command("question.update")
QUESTION_DELETE = register_command("question.delete")
QUESTION_MOVE = register_command("question.move")


class QuestionIn(Schema):
    text: str
    fact_id: str
    trigger: Condition | None = None
    clause_id: str


class QuestionEditIn(Schema):
    text: str
    trigger: Condition | None = None
    clause_id: str
    expected_hash: str


class MoveIn(Schema):
    direction: Literal["up", "down"]
    expected_hash: str


def _find(rule_set: RuleSet, question_id: str) -> Question:
    found = next((q for q in rule_set.questions if q.id == question_id), None)
    if found is None:
        raise validation_error("Question does not exist")
    return found


def _dump(q: Question | None) -> dict[str, Any] | None:
    return None if q is None else {**q.model_dump(mode="json"), "content_hash": content_hash(q)}


def _with(rule_set: RuleSet, questions: list[Question]) -> RuleSet:
    return rule_set.model_copy(update={"questions": tuple(questions)})


def _make(
    question_id: str,
    order: int,
    fact_id: str,
    rule_set: RuleSet,
    attempt: UploadAttempt,
    text: str,
    trigger: Condition | None,
    clause_id: str,
) -> Question:
    clean = logic.clean_question_text(text)
    logic.check_trigger(rule_set, fact_id, trigger)
    source = editor.source_clause(attempt, clause_id)
    try:
        return Question(
            id=question_id,
            fact_id=fact_id,
            text=clean,
            order=order,
            trigger=trigger,
            source_clause=source,
        )
    except ValidationError as exc:
        raise validation_error(logic.first_error(exc)) from None


@router.post(
    "/policy-uploads/{upload_id}/questions",
    response={200: RuleSetEnvelope, **ERRORS},
    auth=editor.admin,
)
def create_question(
    request: HttpRequest,
    upload_id: str,
    payload: QuestionIn,
    idempotency_key: IdempotencyKey = None,
) -> HttpResponse:
    def handle(ctx: CommandContext) -> RuleSetOut:
        upload, attempt, version, rule_set = editor.editable(upload_id)
        fact = next((f for f in rule_set.facts if f.id == payload.fact_id), None)
        if fact is None:
            raise validation_error("Choose a fact", "fact_id")
        if any(q.fact_id == fact.id for q in rule_set.questions):
            raise validation_error("Another question already asks this fact", "fact_id")
        order = max((q.order for q in rule_set.questions), default=0) + 1
        question = _make(
            f"q-{uuid.uuid4().hex[:12]}",
            order,
            fact.id,
            rule_set,
            attempt,
            payload.text,
            payload.trigger,
            payload.clause_id,
        )
        editor.save(version, _with(rule_set, [*rule_set.questions, question]))
        ctx.audit(target_type="question", target_id=question.id, before=None, after=_dump(question))
        return editor.build(upload, attempt, version)

    return run_command(
        request,
        QUESTION_CREATE,
        {"upload_id": upload_id, **editor.body(payload)},
        idempotency_key,
        handle,
    )


@router.put(
    "/policy-uploads/{upload_id}/questions/{question_id}",
    response={200: RuleSetEnvelope, **ERRORS},
    auth=editor.admin,
)
def update_question(
    request: HttpRequest,
    upload_id: str,
    question_id: str,
    payload: QuestionEditIn,
    idempotency_key: IdempotencyKey = None,
) -> HttpResponse:
    def handle(ctx: CommandContext) -> RuleSetOut:
        upload, attempt, version, rule_set = editor.editable(upload_id)
        old = _find(rule_set, question_id)
        editor.check_unchanged(old, payload.expected_hash)
        new = _make(
            old.id,
            old.order,
            old.fact_id,
            rule_set,
            attempt,
            payload.text,
            payload.trigger,
            payload.clause_id,
        )
        editor.save(
            version, _with(rule_set, [new if q.id == old.id else q for q in rule_set.questions])
        )
        ctx.audit(target_type="question", target_id=old.id, before=_dump(old), after=_dump(new))
        return editor.build(upload, attempt, version)

    body = {"upload_id": upload_id, "question_id": question_id, **editor.body(payload)}
    return run_command(request, QUESTION_UPDATE, body, idempotency_key, handle)


@router.delete(
    "/policy-uploads/{upload_id}/questions/{question_id}",
    response={200: RuleSetEnvelope, **ERRORS},
    auth=editor.admin,
)
def delete_question(
    request: HttpRequest,
    upload_id: str,
    question_id: str,
    expected_hash: str,
    idempotency_key: IdempotencyKey = None,
) -> HttpResponse:
    def handle(ctx: CommandContext) -> RuleSetOut:
        upload, attempt, version, rule_set = editor.editable(upload_id)
        old = _find(rule_set, question_id)
        editor.check_unchanged(old, expected_hash)
        count = logic.dependents(rule_set, old)
        if count:
            raise CommandError(
                ErrorCode.IN_USE,
                f"In use by {count} {'question' if count == 1 else 'questions'}",
                InUseDetails(count=count, things="question" if count == 1 else "questions"),
            )
        editor.save(version, _with(rule_set, [q for q in rule_set.questions if q.id != old.id]))
        ReviewMark.objects.filter(version=version, item_id=old.id).delete()
        WorklistItem.objects.filter(version=version, item_id=old.id, kind="question").delete()
        ctx.audit(target_type="question", target_id=old.id, before=_dump(old), after=None)
        return editor.build(upload, attempt, version)

    body = {"upload_id": upload_id, "question_id": question_id, "expected_hash": expected_hash}
    return run_command(request, QUESTION_DELETE, body, idempotency_key, handle)


@router.post(
    "/policy-uploads/{upload_id}/questions/{question_id}/move",
    response={200: RuleSetEnvelope, **ERRORS},
    auth=editor.admin,
)
def move_question(
    request: HttpRequest,
    upload_id: str,
    question_id: str,
    payload: MoveIn,
    idempotency_key: IdempotencyKey = None,
) -> HttpResponse:
    def handle(ctx: CommandContext) -> RuleSetOut:
        upload, attempt, version, rule_set = editor.editable(upload_id)
        ordered = logic.questions_ordered(rule_set)
        index = next((i for i, q in enumerate(ordered) if q.id == question_id), None)
        if index is None:
            raise validation_error("Question does not exist")
        editor.check_unchanged(ordered[index], payload.expected_hash)
        other = index - 1 if payload.direction == "up" else index + 1
        if not 0 <= other < len(ordered):
            raise validation_error("The question cannot move further")
        a, b = ordered[index], ordered[other]
        swapped = {
            a.id: a.model_copy(update={"order": b.order}),
            b.id: b.model_copy(update={"order": a.order}),
        }
        editor.save(version, _with(rule_set, [swapped.get(q.id, q) for q in rule_set.questions]))
        ctx.audit(
            target_type="question",
            target_id=a.id,
            before={"order": {a.id: a.order, b.id: b.order}},
            after={"order": {a.id: b.order, b.id: a.order}},
        )
        return editor.build(upload, attempt, version)

    body = {"upload_id": upload_id, "question_id": question_id, **editor.body(payload)}
    return run_command(request, QUESTION_MOVE, body, idempotency_key, handle)
