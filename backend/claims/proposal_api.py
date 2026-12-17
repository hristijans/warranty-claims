"""Chat Proposals: the assistant proposes a value, only the Technician confirms it (AD-6, AD-7)."""

from typing import Annotated, Any, Literal

from django.http import Http404, HttpRequest, HttpResponse
from django.utils import timezone
from ninja import Header, Router, Schema

from accounts.errors import ForbiddenPrincipal
from accounts.models import ROLE_TECHNICIAN, User
from accounts.permissions import require_role
from commands.errors import CommandError, ErrorCode, ErrorEnvelope, validation_error
from commands.service import CommandContext, register_command, run_command
from commands.service_auth import service_token
from engine import FactType, NextQuestion

from . import answering
from .common import pk as _pk
from .inspection_api import _STARTABLE
from .models import Claim, ClaimStatus, Inspection, InspectionMode, Proposal, ProposalSource

router = Router()
PROPOSAL_PROPOSE = register_command("proposal.propose")
PROPOSAL_CONFIRM = register_command("proposal.confirm")
PROPOSAL_REJECT = register_command("proposal.reject")
_technician = require_role(ROLE_TECHNICIAN)


def technician_not_service(request: HttpRequest) -> Any:
    """A service token reaching a Technician-only command is refused, not merely unauthenticated."""
    if not request.user.is_authenticated and request.headers.get("Authorization", "").startswith(
        "Bearer "
    ):
        raise ForbiddenPrincipal
    return _technician(request)


class ProposeIn(Schema):
    fact_id: str
    raw_value: bool | str | list[str]
    expected_answer_seq: int


class ConfirmIn(Schema):
    normalized_value_hash: str


class ProposalOut(Schema):
    id: str
    inspection_id: str
    question_id: str
    question_text: str
    fact_id: str
    value: bool | str | list[str]  # the stored normalized value, never model text
    unit: str | None
    status: Literal["pending", "confirmed", "expired"]
    normalized_value_hash: str
    answer_seq: int  # the inspection's answer_seq now


class ProposalEnvelope(Schema):
    ok: Literal[True]
    result: ProposalOut


_ERRORS: dict[int | tuple[int, ...], Any] = {
    200: ProposalEnvelope,
    403: ErrorEnvelope,
    409: ErrorEnvelope,
    422: ErrorEnvelope,
}


def _problem(proposal: Proposal, inspection: Inspection, claim: Claim) -> CommandError | None:
    """Why this Proposal can no longer be confirmed, or None while it can."""
    if inspection.deleted_at is not None or claim.deleted_at is not None:
        return CommandError(ErrorCode.INSPECTION_DELETED, "This inspection no longer exists.")
    if claim.status != ClaimStatus.GATHERING_EVIDENCE:
        return CommandError(ErrorCode.INSPECTION_CLOSED, "This inspection is closed.")
    stale = CommandError(ErrorCode.STALE_CLAIM_STATE, "That answer is out of date.")
    if proposal.expired_at is not None or proposal.answer_seq != inspection.answer_seq:
        return stale
    rule_set = answering.rule_set_of(claim)
    decision = answering.decide(claim, rule_set, answering.current_answers(inspection))
    if not isinstance(decision, NextQuestion) or decision.question_id != proposal.question_id:
        return stale
    return None


def _status(
    proposal: Proposal, inspection: Inspection, claim: Claim
) -> Literal["pending", "confirmed", "expired"]:
    if proposal.confirmed_at is not None:
        return "confirmed"
    return "expired" if _problem(proposal, inspection, claim) else "pending"


def _out(proposal: Proposal, inspection: Inspection, claim: Claim) -> ProposalOut:
    rule_set = answering.rule_set_of(claim)
    question = answering.question_of(rule_set, proposal.question_id)
    return ProposalOut(
        id=str(proposal.pk),
        inspection_id=str(inspection.pk),
        question_id=proposal.question_id,
        question_text=question.text if question else "",
        fact_id=proposal.fact_id,
        value=proposal.value,
        unit=proposal.unit or None,
        status=_status(proposal, inspection, claim),
        normalized_value_hash=proposal.value_hash,
        answer_seq=inspection.answer_seq,
    )


@router.post(
    "/internal/inspections/{inspection_id}/proposals",
    response=_ERRORS,
    auth=service_token,
    include_in_schema=False,
)
def propose_answer(
    request: HttpRequest,
    inspection_id: str,
    payload: ProposeIn,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> HttpResponse:
    def handle(ctx: CommandContext) -> ProposalOut:
        pk = _pk(inspection_id)
        inspection = (
            Inspection.objects.select_for_update(of=("self",))
            .select_related("claim__policy_version", "claim__owner")
            .filter(pk=pk)
            .first()
            if pk
            else None
        )
        if inspection is None or inspection.claim.deleted_at is not None:
            raise CommandError(ErrorCode.INSPECTION_DELETED, "This inspection no longer exists.")
        claim = inspection.claim
        owner = claim.owner
        if (
            ctx.principal.on_behalf_of != str(claim.owner_id)
            or not isinstance(owner, User)
            or owner.role != ROLE_TECHNICIAN
        ):
            raise CommandError(ErrorCode.FORBIDDEN_PRINCIPAL, "Role not permitted")
        if inspection.deleted_at is not None:
            raise CommandError(ErrorCode.INSPECTION_DELETED, "This inspection no longer exists.")
        if claim.status not in _STARTABLE:
            raise CommandError(ErrorCode.INSPECTION_CLOSED, "This inspection is closed.")
        if inspection.mode != InspectionMode.CHAT:
            raise validation_error("This inspection is not a chat inspection.")
        if payload.expected_answer_seq != inspection.answer_seq:
            raise CommandError(
                ErrorCode.STALE_CLAIM_STATE, "The inspection changed. Reload the question."
            )
        rule_set = answering.rule_set_of(claim)
        decision = answering.decide(claim, rule_set, answering.current_answers(inspection))
        if not isinstance(decision, NextQuestion) or decision.fact_id != payload.fact_id:
            raise CommandError(ErrorCode.NOT_ASKABLE, "That question is not the current one.")
        fact = next(f for f in rule_set.facts if f.id == decision.fact_id)
        if fact.type is FactType.FILE:
            raise validation_error("Files cannot be answered in chat.", "raw_value")
        value = answering.clean_value(fact, payload.raw_value)
        answering.expire_pending(inspection)  # a newer Proposal replaces any pending one
        proposal = Proposal.objects.create(
            inspection=inspection,
            question_id=decision.question_id,
            fact_id=fact.id,
            value=value,
            raw_value=payload.raw_value,
            unit=fact.unit or "",
            answer_seq=inspection.answer_seq,
            value_hash=answering.value_hash(value),
            source=ProposalSource.CHAT,
        )
        ctx.audit(
            target_type="proposal",
            target_id=str(proposal.pk),
            before=None,
            after={
                "inspection_id": str(inspection.pk),
                "fact_id": fact.id,
                "answer_seq": inspection.answer_seq,
                "value_hash": proposal.value_hash,
            },
        )
        return _out(proposal, inspection, claim)

    body: dict[str, Any] = {
        "inspection_id": inspection_id,
        "on_behalf_of": request.auth.on_behalf_of,  # a replay for another user is a new call
        **payload.model_dump(),
    }
    return run_command(request, PROPOSAL_PROPOSE, body, idempotency_key, handle, csrf=False)


def _load(proposal_id: str, *, lock: bool) -> tuple[Proposal, Inspection, Claim]:
    pk = _pk(proposal_id)
    proposals = Proposal.objects.select_related("inspection")
    proposal = proposals.filter(pk=pk, source=ProposalSource.CHAT).first() if pk else None
    if proposal is None:
        raise Http404
    claim_qs = Claim.all_objects.select_related("policy_version")
    if lock:
        # Lock order matches submit: the claim, then the inspection, then the proposal.
        claim_qs = claim_qs.select_for_update(of=("self",))
    claim = claim_qs.get(pk=proposal.inspection.claim_id)
    inspections = Inspection.objects.filter(pk=proposal.inspection_id)
    inspection = (inspections.select_for_update() if lock else inspections).get()
    if lock:
        proposal = Proposal.objects.select_for_update().get(pk=proposal.pk)
    return proposal, inspection, claim


@router.post(
    "/proposals/{proposal_id}/confirm",
    response=_ERRORS,
    auth=technician_not_service,
)
def confirm_proposal(
    request: HttpRequest,
    proposal_id: str,
    payload: ConfirmIn,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> HttpResponse:
    def handle(ctx: CommandContext) -> ProposalOut:
        try:
            proposal, inspection, claim = _load(proposal_id, lock=True)
        except Http404:
            raise CommandError(
                ErrorCode.INSPECTION_DELETED, "That answer no longer exists."
            ) from None
        if claim.owner_id != request.auth.pk:
            raise CommandError(ErrorCode.FORBIDDEN_PRINCIPAL, "Role not permitted")
        if payload.normalized_value_hash != proposal.value_hash:
            raise validation_error(
                "That is not the value that was proposed.", "normalized_value_hash"
            )
        if proposal.confirmed_at is not None:
            raise CommandError(ErrorCode.DUPLICATE, "That answer was already confirmed.")
        problem = _problem(proposal, inspection, claim)
        if problem is not None:
            raise problem
        rule_set = answering.rule_set_of(claim)
        answers = answering.current_answers(inspection)
        answering.commit_answer(ctx, inspection, claim, rule_set, answers, proposal)
        proposal.refresh_from_db()
        return _out(proposal, inspection, claim)

    body: dict[str, Any] = {"proposal_id": proposal_id, **payload.model_dump()}
    return run_command(request, PROPOSAL_CONFIRM, body, idempotency_key, handle)


@router.post(
    "/proposals/{proposal_id}/reject",
    response=_ERRORS,
    auth=technician_not_service,
)
def reject_proposal(
    request: HttpRequest,
    proposal_id: str,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> HttpResponse:
    """The Technician discards a proposed value. No Answer is written; it simply expires."""

    def handle(ctx: CommandContext) -> ProposalOut:
        try:
            proposal, inspection, claim = _load(proposal_id, lock=True)
        except Http404:
            raise CommandError(
                ErrorCode.INSPECTION_DELETED, "That answer no longer exists."
            ) from None
        if claim.owner_id != request.auth.pk:
            raise CommandError(ErrorCode.FORBIDDEN_PRINCIPAL, "Role not permitted")
        if proposal.confirmed_at is not None:
            raise CommandError(ErrorCode.DUPLICATE, "That answer was already confirmed.")
        if proposal.expired_at is None:
            proposal.expired_at = timezone.now()
            proposal.save(update_fields=["expired_at"])
            ctx.audit(
                target_type="inspection",
                target_id=str(inspection.pk),
                before={"proposal_id": str(proposal.pk), "status": "pending"},
                after={"proposal_id": str(proposal.pk), "status": "rejected"},
            )
        return _out(proposal, inspection, claim)

    return run_command(
        request, PROPOSAL_REJECT, {"proposal_id": proposal_id}, idempotency_key, handle
    )


@router.get("/proposals/{proposal_id}", response={200: ProposalEnvelope}, auth=_technician)
def read_proposal(request: HttpRequest, proposal_id: str) -> dict[str, Any]:
    proposal, inspection, claim = _load(proposal_id, lock=False)
    if claim.owner_id != request.auth.pk:
        raise ForbiddenPrincipal
    return {"ok": True, "result": _out(proposal, inspection, claim)}
