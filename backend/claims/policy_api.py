"""The policy text a claim is pinned to, for the technician who owns the claim to read."""

from typing import Any, Literal

from django.http import Http404, HttpRequest
from ninja import Router, Schema

from accounts.errors import ForbiddenPrincipal
from accounts.models import ROLE_TECHNICIAN
from accounts.permissions import require_role
from policies import clauses as logic
from policies.models import AttemptStatus, Clause, GuidanceText, PolicyUpload, UploadAttempt

from .common import pk as _pk
from .models import Claim

router = Router()
_technician = require_role(ROLE_TECHNICIAN)


class ClauseOut(Schema):
    id: str
    label: str
    page: int
    text: str


class PolicyContent(Schema):
    claim_id: str
    brand: str
    guidance: list[ClauseOut]
    clauses: list[ClauseOut]


class PolicyEnvelope(Schema):
    ok: Literal[True]
    result: PolicyContent


def _attempt(upload: PolicyUpload) -> UploadAttempt | None:
    found: UploadAttempt | None = (
        upload.attempts.filter(status=AttemptStatus.SUCCEEDED).order_by("-number").first()
    )
    return found if found is not None and found.text_file else None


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
    attempt = _attempt(upload)
    clauses: list[ClauseOut] = []
    spans: dict[tuple[int, int], str] = {}
    if attempt is not None:
        with attempt.text_file.open("rb") as handle:
            text = handle.read().decode("utf-8")
        stored = list(Clause.objects.filter(attempt=attempt).order_by("char_start"))
        if stored:
            ordered = [(str(c.pk), c.label, c.char_start, c.char_end) for c in stored]
        else:  # clauses are normally created when an admin opens the source; derive them if not
            ordered = [
                (f"s{s.start}", i + 1, s.start, s.end)
                for i, s in enumerate(logic.initial_spans(text))
            ]
        for clause_id, label, start, end in ordered:
            clauses.append(
                ClauseOut(
                    id=clause_id,
                    label=f"C{label}",
                    page=logic.page_of(attempt.page_offsets, start),
                    text=text[start:end],
                )
            )
            spans[(start, end)] = clause_id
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
