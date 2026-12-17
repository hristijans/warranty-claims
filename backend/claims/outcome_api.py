"""The outcome message a technician tells the customer after submit. A read: it writes nothing."""

from typing import Any, Literal

from django.http import Http404, HttpRequest, HttpResponse
from ninja import Router, Schema

from accounts.errors import ForbiddenPrincipal
from accounts.models import ROLE_TECHNICIAN
from accounts.permissions import require_role
from commands.errors import CommandError, ErrorEnvelope, validation_error
from commands.service import error_response

from .answer_api import AnsweredOut, _state
from .clause_lookup import QuotedClauseOut, clause_list
from .common import ClaimOut
from .common import out as _out
from .common import pk as _pk
from .models import Claim, ClaimStatus, Decision

router = Router()
_technician = require_role(ROLE_TECHNICIAN)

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
    auth=_technician,
)
def claim_outcome(request: HttpRequest, claim_id: str) -> HttpResponse | dict[str, Any]:
    try:
        return _outcome(request, claim_id)
    except CommandError as error:
        return error_response(error)


def _outcome(request: HttpRequest, claim_id: str) -> dict[str, Any]:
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
    if claim.owner_id != request.auth.pk:
        raise ForbiddenPrincipal
    if claim.status == ClaimStatus.AWAITING_ADMIN_DECISION:
        result = OutcomeOut(
            outcome="awaiting_review",
            message=ESCALATION_MESSAGE,
            clause=None,
            answers=[],
            claim=_out(claim),
        )
        return {"ok": True, "result": result}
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
    return {"ok": True, "result": result}
