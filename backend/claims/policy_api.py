"""The policy text a claim is pinned to, for the technician who owns the claim to read."""

from typing import Any, Literal

from django.http import Http404, HttpRequest
from ninja import Router, Schema

from accounts.errors import ForbiddenPrincipal
from accounts.models import ROLE_TECHNICIAN
from accounts.permissions import require_role
from policies.models import GuidanceText

from .clause_lookup import QuotedClauseOut, clause_list
from .common import pk as _pk
from .models import Claim

router = Router()
_technician = require_role(ROLE_TECHNICIAN)


class PolicyContent(Schema):
    claim_id: str
    brand: str
    guidance: list[QuotedClauseOut]
    clauses: list[QuotedClauseOut]


class PolicyEnvelope(Schema):
    ok: Literal[True]
    result: PolicyContent


@router.get("/claims/{claim_id}/policy", response={200: PolicyEnvelope}, auth=_technician)
def claim_policy(request: HttpRequest, claim_id: str) -> dict[str, Any]:
    """Guidance Text and clauses of the pinned version only. No Rule, Question, Fact or flag."""
    pk = _pk(claim_id)
    claim = (
        Claim.objects.select_related("policy_version__upload__brand").filter(pk=pk).first()
        if pk
        else None
    )
    if claim is None:
        raise Http404
    if claim.owner_id != request.auth.pk:
        raise ForbiddenPrincipal
    version = claim.policy_version
    upload = version.upload
    clauses, spans = clause_list(upload)
    by_id = {c.id: c for c in clauses}
    guidance = [
        by_id[spans[(g.char_start, g.char_end)]]
        for g in GuidanceText.objects.filter(version=version).order_by("char_start")
        if (g.char_start, g.char_end) in spans
    ]
    return {
        "ok": True,
        "result": PolicyContent(
            claim_id=str(claim.pk), brand=upload.brand.name, guidance=guidance, clauses=clauses
        ),
    }
