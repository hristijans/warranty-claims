"""Submit an inspection: fix the claim's result from the engine, once."""

from typing import Annotated, Any

from django.db import IntegrityError, transaction
from django.http import HttpRequest, HttpResponse
from django.utils import timezone
from ninja import Header, Router, Schema
from notifications.models import CLAIM_ESCALATED
from notifications.service import active_admins, notify

from accounts.models import ROLE_TECHNICIAN
from accounts.permissions import require_role
from commands.errors import CommandError, ErrorCode, ErrorEnvelope, validation_error
from commands.service import CommandContext, register_command, run_command
from engine import NextQuestion

from . import answering
from .common import ClaimEnvelope, ClaimOut, out
from .common import pk as _pk
from .models import Claim, ClaimStatus, DecidedBy, Decision, Evaluation, Inspection

router = Router()
INSPECTION_SUBMIT = register_command("inspection.submit")
_technician = require_role(ROLE_TECHNICIAN)


class SubmitIn(Schema):
    expected_answer_seq: int


@router.post(
    "/inspections/{inspection_id}/submit",
    response={200: ClaimEnvelope, 403: ErrorEnvelope, 409: ErrorEnvelope, 422: ErrorEnvelope},
    auth=_technician,
)
def submit_inspection(
    request: HttpRequest,
    inspection_id: str,
    payload: SubmitIn,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> HttpResponse:
    def handle(ctx: CommandContext) -> ClaimOut:
        pk = _pk(inspection_id)
        # Lock order: the claim row first, then its inspections.
        found = (
            Inspection.objects.filter(pk=pk).values_list("claim_id", flat=True).first()
            if pk
            else None
        )
        claim = (
            Claim.all_objects.select_for_update(of=("self",))
            .select_related("policy_version", "brand", "battery_type", "customer")
            .filter(pk=found)
            .first()
            if found
            else None
        )
        if claim is None or claim.deleted_at is not None:
            raise CommandError(ErrorCode.INSPECTION_DELETED, "This inspection no longer exists.")
        if claim.owner_id != request.auth.pk:
            raise CommandError(ErrorCode.FORBIDDEN_PRINCIPAL, "Role not permitted")
        live = list(
            Inspection.objects.select_for_update().filter(claim=claim, deleted_at__isnull=True)
        )
        inspection = next((i for i in live if i.pk == pk), None)
        if inspection is None:
            raise CommandError(ErrorCode.INSPECTION_DELETED, "This inspection no longer exists.")
        if claim.status != ClaimStatus.GATHERING_EVIDENCE:
            raise CommandError(ErrorCode.INSPECTION_CLOSED, "This inspection is closed.")
        if payload.expected_answer_seq != inspection.answer_seq:
            raise CommandError(
                ErrorCode.STALE_CLAIM_STATE, "The inspection changed. Reload the question."
            )
        rule_set = answering.rule_set_of(claim)
        decision = answering.decide(claim, rule_set, answering.current_answers(inspection))
        if isinstance(decision, NextQuestion):
            raise validation_error("Answer every question before submitting.")
        evaluation = Evaluation.objects.filter(
            inspection=inspection,
            answer_seq=inspection.answer_seq,
            superseded_at__isnull=True,
            kind__in=("recommendation", "escalation"),
        ).first()
        if evaluation is None:
            evaluation = answering.persist_evaluation(
                inspection, claim, decision, inspection.answer_seq
            )
        before_status = str(claim.status)
        made: Decision | None = None
        if evaluation.kind == "recommendation":
            claim.status = ClaimStatus.DECIDED
            try:
                with transaction.atomic():
                    made = Decision.objects.create(
                        claim=claim,
                        evaluation=evaluation,
                        outcome=evaluation.outcome,
                        decided_by=DecidedBy.ENGINE_ON_SUBMIT,
                    )
            except IntegrityError:
                raise CommandError(
                    ErrorCode.DUPLICATE, "This claim already has a decision."
                ) from None
        else:
            claim.status = ClaimStatus.AWAITING_ADMIN_DECISION
            claim.escalated_at = timezone.now()
            notify(
                active_admins(),
                CLAIM_ESCALATED,
                str(claim.pk),
                f"Claim {claim.claim_id} awaiting review",
            )
        claim.save(update_fields=["status", "escalated_at"])
        others = [i for i in live if i.pk != inspection.pk]
        now = timezone.now()
        for live_inspection in live:
            answering.expire_pending(live_inspection)  # nothing is confirmable once submitted
        if others:
            Inspection.objects.filter(pk__in=[i.pk for i in others]).update(deleted_at=now)
        ctx.audit(
            target_type="inspection",
            target_id=str(inspection.pk),
            before={"answer_seq": inspection.answer_seq},
            after={
                "submitted": True,
                "evaluation_id": str(evaluation.pk),
                "deleted_inspection_ids": sorted(str(i.pk) for i in others),
            },
        )
        if made is not None:
            ctx.audit(
                target_type="decision",
                target_id=str(made.pk),
                before=None,
                after={
                    "claim_id": str(claim.pk),
                    "evaluation_id": str(evaluation.pk),
                    "outcome": made.outcome,
                    "decided_by": made.decided_by,
                },
            )
        ctx.audit(
            target_type="claim",
            target_id=str(claim.pk),
            before={"status": before_status},
            after={"status": str(claim.status)},
        )
        return out(claim)

    body: dict[str, Any] = {"inspection_id": inspection_id, **payload.model_dump()}
    return run_command(request, INSPECTION_SUBMIT, body, idempotency_key, handle)
