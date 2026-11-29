"""The inspection state a technician sees, and the command that answers the next question."""

from typing import Annotated, Any, Literal

from django.http import Http404, HttpRequest, HttpResponse
from django.utils import timezone
from ninja import Header, Router, Schema

from accounts.errors import ForbiddenPrincipal
from accounts.models import ROLE_TECHNICIAN
from accounts.permissions import require_role
from commands.errors import CommandError, ErrorCode, ErrorEnvelope
from commands.service import CommandContext, register_command, run_command
from engine import FactType, NextQuestion

from . import answering
from .common import PhotoOut, photo_out
from .common import pk as _pk
from .inspection_api import _STARTABLE
from .models import Answer, ClaimPhoto, Inspection, Proposal, ProposalSource

router = Router()
ANSWER_SUBMIT = register_command("answer.submit")
ANSWER_EDIT = register_command("answer.edit")
_technician = require_role(ROLE_TECHNICIAN)


class AnswerIn(Schema):
    question_id: str
    value: bool | str | list[str]
    expected_answer_seq: int


class EditIn(Schema):
    value: bool | str | list[str]
    expected_answer_seq: int


class QuestionOut(Schema):
    id: str
    text: str
    type: Literal["boolean", "number", "date", "text", "choice", "multi_choice", "file"]
    unit: str | None
    help: str | None  # the valid range in words, for a number
    options: list[str]


class AnsweredOut(Schema):
    answer_id: str
    question_id: str
    text: str
    type: Literal["boolean", "number", "date", "text", "choice", "multi_choice", "file"]
    value: bool | str | list[str]
    unit: str | None
    options: list[str]
    file: PhotoOut | None = None  # the image of a file answer


class StateOut(Schema):
    inspection_id: str
    claim_id: str
    answer_seq: int
    editable: bool
    answered: list[AnsweredOut]
    current: QuestionOut | None
    done: bool  # no question is left; the outcome is never shown before submit


class StateEnvelope(Schema):
    ok: Literal[True]
    result: StateOut


def _is_file(rule_set: Any, answer: Answer) -> bool:
    fact = next((f for f in rule_set.facts if f.id == answer.fact_id), None)
    return fact is not None and fact.type is FactType.FILE


def _state(inspection: Inspection) -> StateOut:
    claim = inspection.claim
    rule_set = answering.rule_set_of(claim)
    facts = {f.id: f for f in rule_set.facts}
    answers = answering.current_answers(inspection)
    decision = answering.decide(claim, rule_set, answers)
    order = {q.id: q.order for q in rule_set.questions}
    rows: list[AnsweredOut] = []
    files = {
        str(p.pk): p
        for p in ClaimPhoto.objects.filter(
            pk__in=[
                int(a.value)
                for a in answers
                if facts.get(a.fact_id) and facts[a.fact_id].type is FactType.FILE
            ]
        )
    }
    for a in sorted(answers, key=lambda a: order.get(a.question_id, 0)):
        q = answering.question_of(rule_set, a.question_id)
        fact = facts.get(a.fact_id)
        if q is None or fact is None:
            continue
        rows.append(
            AnsweredOut(
                answer_id=str(a.pk),
                question_id=q.id,
                text=q.text,
                type=fact.type.value,
                value=a.value,
                unit=fact.unit,
                options=list(fact.options),
                file=photo_out(files[a.value])
                if fact.type is FactType.FILE and a.value in files
                else None,
            )
        )
    current = None
    if isinstance(decision, NextQuestion):
        q = answering.question_of(rule_set, decision.question_id)
        fact = facts[decision.fact_id]
        assert q is not None
        current = QuestionOut(
            id=q.id,
            text=q.text,
            type=fact.type.value,
            unit=fact.unit,
            help=answering.range_message(fact) if fact.type is FactType.NUMBER else None,
            options=list(fact.options),
        )
    return StateOut(
        inspection_id=str(inspection.pk),
        claim_id=str(inspection.claim_id),
        answer_seq=inspection.answer_seq,
        editable=claim.status in _STARTABLE and inspection.deleted_at is None,
        answered=rows,
        current=current,
        done=current is None,
    )


@router.get("/inspections/{inspection_id}/state", response={200: StateEnvelope}, auth=_technician)
def inspection_state(request: HttpRequest, inspection_id: str) -> dict[str, Any]:
    pk = _pk(inspection_id)
    inspection = (
        Inspection.objects.select_related("claim__policy_version")
        .filter(pk=pk, deleted_at__isnull=True, claim__deleted_at__isnull=True)
        .first()
        if pk
        else None
    )
    if inspection is None:
        raise Http404
    if inspection.claim.owner_id != request.auth.pk:
        raise ForbiddenPrincipal
    return {"ok": True, "result": _state(inspection)}


@router.post(
    "/inspections/{inspection_id}/answers",
    response={200: StateEnvelope, 403: ErrorEnvelope, 409: ErrorEnvelope, 422: ErrorEnvelope},
    auth=_technician,
)
def submit_answer(
    request: HttpRequest,
    inspection_id: str,
    payload: AnswerIn,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> HttpResponse:
    def handle(ctx: CommandContext) -> StateOut:
        pk = _pk(inspection_id)
        inspection = (
            Inspection.objects.select_for_update(of=("self",))
            .select_related("claim__policy_version")
            .filter(pk=pk)
            .first()
            if pk
            else None
        )
        if inspection is None or inspection.claim.deleted_at is not None:
            raise CommandError(ErrorCode.INSPECTION_DELETED, "This inspection no longer exists.")
        claim = inspection.claim
        if claim.owner_id != request.auth.pk:
            raise CommandError(ErrorCode.FORBIDDEN_PRINCIPAL, "Role not permitted")
        if inspection.deleted_at is not None:
            raise CommandError(ErrorCode.INSPECTION_DELETED, "This inspection no longer exists.")
        if claim.status not in _STARTABLE:
            raise CommandError(ErrorCode.INSPECTION_CLOSED, "This inspection is closed.")
        if payload.expected_answer_seq != inspection.answer_seq:
            raise CommandError(
                ErrorCode.STALE_CLAIM_STATE, "The inspection changed. Reload the question."
            )
        rule_set = answering.rule_set_of(claim)
        answers = answering.current_answers(inspection)
        decision = answering.decide(claim, rule_set, answers)
        if not isinstance(decision, NextQuestion) or decision.question_id != payload.question_id:
            raise CommandError(ErrorCode.NOT_ASKABLE, "That question is not the current one.")
        fact = next(f for f in rule_set.facts if f.id == decision.fact_id)
        file = (
            answering.take_file(payload.value, request.auth) if fact.type is FactType.FILE else None
        )
        value = str(file.pk) if file else answering.clean_value(fact, payload.value)

        proposal = Proposal.objects.create(
            inspection=inspection,
            question_id=decision.question_id,
            fact_id=fact.id,
            value=value,
            source=ProposalSource.FORM,
            confirmed_at=timezone.now(),
        )
        inspection.answer_seq += 1
        inspection.save(update_fields=["answer_seq"])
        answer = Answer.objects.create(
            inspection=inspection,
            proposal=proposal,
            question_id=proposal.question_id,
            fact_id=fact.id,
            value=value,
            seq=inspection.answer_seq,
        )
        if file is not None:
            file.inspection = inspection
            file.save(update_fields=["inspection"])
        after = answering.decide(claim, rule_set, [*answers, answer])
        answering.persist_evaluation(inspection, claim, after, inspection.answer_seq)
        # Ids and counters only: no answer text beyond the fact id.
        ctx.audit(
            target_type="inspection",
            target_id=str(inspection.pk),
            before={"answer_seq": inspection.answer_seq - 1},
            after={
                "answer_seq": inspection.answer_seq,
                "answer_id": str(answer.pk),
                "fact_id": fact.id,
                **({"file_id": str(file.pk)} if file else {}),
            },
        )
        return _state(inspection)

    body: dict[str, Any] = {"inspection_id": inspection_id, **payload.model_dump()}
    return run_command(request, ANSWER_SUBMIT, body, idempotency_key, handle)


@router.put(
    "/inspections/{inspection_id}/answers/{answer_id}",
    response={200: StateEnvelope, 403: ErrorEnvelope, 409: ErrorEnvelope, 422: ErrorEnvelope},
    auth=_technician,
)
def edit_answer(
    request: HttpRequest,
    inspection_id: str,
    answer_id: str,
    payload: EditIn,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> HttpResponse:
    def handle(ctx: CommandContext) -> StateOut:
        pk = _pk(inspection_id)
        inspection = (
            Inspection.objects.select_for_update(of=("self",))
            .select_related("claim__policy_version")
            .filter(pk=pk)
            .first()
            if pk
            else None
        )
        if inspection is None or inspection.claim.deleted_at is not None:
            raise CommandError(ErrorCode.INSPECTION_DELETED, "This inspection no longer exists.")
        claim = inspection.claim
        if claim.owner_id != request.auth.pk:
            raise CommandError(ErrorCode.FORBIDDEN_PRINCIPAL, "Role not permitted")
        if inspection.deleted_at is not None:
            raise CommandError(ErrorCode.INSPECTION_DELETED, "This inspection no longer exists.")
        if claim.status not in _STARTABLE:
            raise CommandError(ErrorCode.INSPECTION_CLOSED, "This inspection is closed.")
        if payload.expected_answer_seq != inspection.answer_seq:
            raise CommandError(
                ErrorCode.STALE_CLAIM_STATE, "The inspection changed. Reload the question."
            )
        answers = answering.current_answers(inspection)
        old = next((a for a in answers if str(a.pk) == answer_id), None)
        if old is None:
            raise CommandError(ErrorCode.NOT_ASKABLE, "That answer is no longer current.")
        rule_set = answering.rule_set_of(claim)
        fact = next((f for f in rule_set.facts if f.id == old.fact_id), None)
        if fact is None:
            raise CommandError(ErrorCode.NOT_ASKABLE, "That answer is no longer current.")
        if fact.type is FactType.FILE:
            if str(payload.value) == old.value:
                return _state(inspection)
            file = answering.take_file(payload.value, request.auth)
            value = str(file.pk)
        else:
            file = None
            value = answering.clean_value(fact, payload.value)
        if value == old.value:
            return _state(inspection)  # nothing changed: no new answer, no sequence bump

        now = timezone.now()
        old.superseded_at = now
        old.save(update_fields=["superseded_at"])
        proposal = Proposal.objects.create(
            inspection=inspection,
            question_id=old.question_id,
            fact_id=old.fact_id,
            value=value,
            source=ProposalSource.FORM,
            confirmed_at=now,
        )
        inspection.answer_seq += 1
        inspection.save(update_fields=["answer_seq"])
        new = Answer.objects.create(
            inspection=inspection,
            proposal=proposal,
            question_id=old.question_id,
            fact_id=old.fact_id,
            value=value,
            seq=inspection.answer_seq,
        )
        kept, dropped = answering.prune(rule_set, [new if a.pk == old.pk else a for a in answers])
        for gone in dropped:
            gone.superseded_at = now
            gone.save(update_fields=["superseded_at"])
        # Replaced and dropped files are removed by the 24-hour cleanup.
        gone_files = [a.value for a in dropped if _is_file(rule_set, a)]
        if fact.type is FactType.FILE:
            gone_files.append(old.value)
        if file is not None:
            file.inspection = inspection
            file.save(update_fields=["inspection"])
        ClaimPhoto.objects.filter(
            pk__in=[int(v) for v in gone_files], inspection=inspection, detached_at__isnull=True
        ).update(detached_at=now)
        after = answering.decide(claim, rule_set, kept)
        answering.persist_evaluation(inspection, claim, after, inspection.answer_seq)
        ctx.audit(
            target_type="inspection",
            target_id=str(inspection.pk),
            before={"answer_seq": inspection.answer_seq - 1, "answer_id": str(old.pk)},
            after={
                "answer_seq": inspection.answer_seq,
                "answer_id": str(new.pk),
                "fact_id": fact.id,
                "dropped": sorted(str(a.pk) for a in dropped),
                **({"file_id": str(file.pk)} if file else {}),
            },
        )
        return _state(inspection)

    body: dict[str, Any] = {
        "inspection_id": inspection_id,
        "answer_id": answer_id,
        **payload.model_dump(),
    }
    return run_command(request, ANSWER_EDIT, body, idempotency_key, handle)
