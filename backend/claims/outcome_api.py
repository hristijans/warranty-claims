"""The outcome message a technician tells the customer after submit. A read: it writes nothing."""

import uuid
from typing import Any, Literal

from django.http import Http404, HttpRequest, HttpResponse
from ninja import Router, Schema

from accounts.errors import ForbiddenPrincipal
from accounts.models import ROLE_ADMIN, ROLE_TECHNICIAN
from accounts.permissions import require_role
from commands.errors import CommandError, ErrorEnvelope, validation_error
from commands.service import error_response

from . import answering
from .answer_api import AnsweredOut, _state
from .clause_lookup import QuotedClauseOut, clause_list
from .common import ClaimOut
from .common import out as _out
from .common import pk as _pk
from .models import Claim, ClaimStatus, Decision

router = Router()
_staff = require_role(ROLE_TECHNICIAN, ROLE_ADMIN)

# Fixed wording chosen by code from the Outcome. Never model, customer or free text.
MESSAGES = {
    "replace": "Replace. The battery qualifies for replacement under the policy.",
    "repair": "Repair. The battery qualifies for repair under the policy.",
    "reject": "Reject. The battery does not qualify under the policy.",
}
ESCALATION_MESSAGE = (
    "Your claim needs a review. An administrator will decide, and you'll be notified."
)


class OutcomeOut(Schema):
    outcome: Literal["replace", "repair", "reject", "awaiting_review"]
    message: str
    clause: QuotedClauseOut | None
    reason: str | None = None  # an Admin's reason, shown on screen and kept off the PDF
    answers: list[AnsweredOut]
    claim: ClaimOut


class OutcomeEnvelope(Schema):
    ok: Literal[True]
    result: OutcomeOut


def _unresolved() -> CommandError:
    return validation_error("The policy clause for this outcome could not be found.")


@router.get(
    "/claims/{claim_id}/outcome",
    response={200: OutcomeEnvelope, 422: ErrorEnvelope},
    auth=_staff,
)
def claim_outcome(request: HttpRequest, claim_id: str) -> HttpResponse | dict[str, Any]:
    try:
        return _outcome(request, claim_id)
    except CommandError as error:
        return error_response(error)


def read_claim(request: HttpRequest, claim_id: str) -> Claim:
    """A live claim the caller may read: a Technician's own, or any for an Admin."""
    pk = _pk(claim_id)
    claim = (
        Claim.objects.select_related("brand", "battery_type", "customer", "policy_version__upload")
        .filter(pk=pk, deleted_at__isnull=True)
        .first()
        if pk
        else None
    )
    if claim is None:
        raise Http404
    if request.auth.role != ROLE_ADMIN and claim.owner_id != request.auth.pk:
        raise ForbiddenPrincipal
    found: Claim = claim
    return found


def _outcome(request: HttpRequest, claim_id: str) -> dict[str, Any]:
    claim = read_claim(request, claim_id)
    return {"ok": True, "result": build_outcome(claim)}


def build_outcome(claim: Claim) -> OutcomeOut:
    """What the outcome screen and the PDF both show. Wording is chosen by code."""
    if claim.status == ClaimStatus.AWAITING_ADMIN_DECISION:
        result = OutcomeOut(
            outcome="awaiting_review",
            message=ESCALATION_MESSAGE,
            clause=None,
            answers=[],
            claim=_out(claim),
        )
        return result
    decision = (
        Decision.objects.select_related("evaluation__inspection__claim__policy_version")
        .filter(claim=claim)
        .first()
        if claim.status == ClaimStatus.DECIDED
        else None
    )
    if decision is None:
        raise validation_error("This claim has no outcome yet.")
    message = MESSAGES.get(decision.outcome)
    if decision.decided_by == "admin":
        return _admin_decided(claim, decision, message)
    ref = decision.evaluation.clause
    if message is None or not isinstance(ref, dict):
        raise _unresolved()
    upload = claim.policy_version.upload
    clauses, spans = clause_list(upload)
    try:
        span = (int(ref["char_start"]), int(ref["char_end"]))
    except (KeyError, TypeError, ValueError):
        raise _unresolved() from None
    clause_id = spans.get(span)
    if str(ref.get("document_id")) != str(upload.pk) or clause_id is None:
        raise _unresolved()
    clause = next(c for c in clauses if c.id == clause_id)
    result = OutcomeOut(
        outcome=decision.outcome,
        message=message,
        clause=clause,
        answers=_state(decision.evaluation.inspection).answered,
        claim=_out(claim),
    )
    return result


def _admin_decided(claim: Claim, decision: Decision, message: str | None) -> OutcomeOut:
    """An Admin's Decision: the clause of the Rule behind the escalation, if it has one."""
    from .escalation_api import rule_clauses

    if message is None:
        raise _unresolved()
    rule_ids = set(decision.evaluation.detail.get("rule_ids", []))
    rules = [r for r in answering.rule_set_of(claim).rules if r.id in rule_ids]
    quoted = rule_clauses(claim, rules)
    clause = next((quoted[r.id] for r in rules if quoted[r.id] is not None), None)
    return OutcomeOut(
        outcome=decision.outcome,
        message=message,
        clause=clause,
        reason=decision.reason or None,
        answers=_state(decision.evaluation.inspection).answered,
        claim=_out(claim),
    )


@router.get("/claims/{claim_id}/outcome.pdf", response={200: None, 422: ErrorEnvelope}, auth=_staff)
def claim_outcome_pdf(request: HttpRequest, claim_id: str) -> HttpResponse:
    """A plain outcome PDF for a decided claim. Built on demand, not stored; one audit row."""
    from commands.models import AuditEntry

    from .outcome_pdf import build_pdf

    claim = read_claim(request, claim_id)
    decision = Decision.objects.filter(claim=claim).first()
    if claim.status != ClaimStatus.DECIDED or decision is None:
        return error_response(validation_error("Only a decided claim has an outcome PDF."))
    try:
        outcome = build_outcome(claim)
    except CommandError as error:
        return error_response(error)
    body = build_pdf(outcome, claim.customer, decision.created_at)
    AuditEntry.objects.create(
        principal_kind="user",
        principal_id=str(request.auth.pk),
        command="claim.outcome_pdf",
        target_type="claim",
        target_id=str(claim.pk),
        before=None,
        after={"claim_id": claim.claim_id},
        idempotency_key=f"pdf-{claim.pk}-{uuid.uuid4().hex}",
    )
    response = HttpResponse(body, content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="claim-{claim.claim_id}.pdf"'
    response["Cache-Control"] = "no-store"
    return response
