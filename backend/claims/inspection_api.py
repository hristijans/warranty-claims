"""Inspections: start an attempt on an owned claim and list the attempts."""

from typing import Annotated, Any, Literal

from django.http import Http404, HttpRequest, HttpResponse
from ninja import Header, Router, Schema

from accounts.errors import ForbiddenPrincipal
from accounts.models import ROLE_ADMIN, ROLE_TECHNICIAN
from accounts.permissions import require_role
from commands.errors import CommandError, ErrorCode, ErrorEnvelope, validation_error
from commands.rulesets import StoredRuleSetUnusable, load_rule_set
from commands.service import CommandContext, register_command, run_command
from engine import RuleSetInvalid, validate_rule_set

from .common import pk as _pk
from .models import Claim, ClaimStatus, Inspection

router = Router()
INSPECTION_START = register_command("inspection.start")
_technician = require_role(ROLE_TECHNICIAN)
_staff = require_role(ROLE_TECHNICIAN, ROLE_ADMIN)
_STARTABLE = {ClaimStatus.OPENED, ClaimStatus.GATHERING_EVIDENCE}


class StartIn(Schema):
    mode: Literal["form", "chat"] = "form"


class InspectionOut(Schema):
    id: str
    claim_id: str
    number: int
    label: str
    mode: Literal["form", "chat"]
    answered: int
    created_at: str


class InspectionEnvelope(Schema):
    ok: Literal[True]
    result: InspectionOut


class InspectionList(Schema):
    items: list[InspectionOut]  # oldest first; the last one is the working attempt


class InspectionListEnvelope(Schema):
    ok: Literal[True]
    result: InspectionList


def _out(i: Inspection) -> InspectionOut:
    return InspectionOut(
        id=str(i.pk),
        claim_id=str(i.claim_id),
        number=i.number,
        label=f"Attempt {i.number}",
        mode=i.mode,
        answered=i.answers.filter(superseded_at__isnull=True).count(),
        created_at=i.created_at.isoformat(),
    )


def _owned(request: HttpRequest, claim: Claim | None) -> Claim:
    if claim is None:
        raise Http404
    if claim.owner_id != request.auth.pk:
        raise ForbiddenPrincipal
    return claim


@router.get("/claims/{claim_id}/inspections", response={200: InspectionListEnvelope}, auth=_staff)
def list_inspections(request: HttpRequest, claim_id: str) -> dict[str, Any]:
    pk = _pk(claim_id)
    claim = Claim.objects.filter(pk=pk).first() if pk else None
    if request.auth.role != ROLE_ADMIN:  # an Admin may read any claim's attempts
        claim = _owned(request, claim)
    elif claim is None:
        raise Http404
    rows = Inspection.objects.filter(claim=claim, deleted_at__isnull=True).order_by("number")
    return {"ok": True, "result": {"items": [_out(i) for i in rows]}}


@router.post(
    "/claims/{claim_id}/inspections",
    response={200: InspectionEnvelope, 403: ErrorEnvelope, 422: ErrorEnvelope},
    auth=_technician,
)
def start_inspection(
    request: HttpRequest,
    claim_id: str,
    payload: StartIn,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> HttpResponse:
    def handle(ctx: CommandContext) -> InspectionOut:
        pk = _pk(claim_id)
        claim = (
            Claim.objects.select_for_update(of=("self",))
            .select_related("policy_version")
            .filter(pk=pk)
            .first()
            if pk
            else None
        )
        if claim is None:
            raise validation_error("Claim does not exist")
        if claim.owner_id != request.auth.pk:
            raise CommandError(ErrorCode.FORBIDDEN_PRINCIPAL, "Role not permitted")
        if claim.status not in _STARTABLE:
            raise validation_error("This claim can no longer be inspected.")
        try:
            validate_rule_set(load_rule_set(claim.policy_version.rule_set))
        except RuleSetInvalid as exc:
            cause = "; ".join(f"{v.object_kind} {v.object_id}: {v.code}" for v in exc.violations)
            raise validation_error(
                f"The policy cannot be used for an inspection ({cause})."
            ) from None
        except StoredRuleSetUnusable as exc:
            raise validation_error(
                f"The policy cannot be used for an inspection ({exc})."
            ) from None
        last = Inspection.objects.filter(claim=claim).order_by("-number").first()
        inspection = Inspection.objects.create(
            claim=claim, number=(last.number + 1) if last else 1, mode=payload.mode
        )
        if claim.status == ClaimStatus.OPENED:
            claim.status = ClaimStatus.GATHERING_EVIDENCE
            claim.save(update_fields=["status"])
        ctx.audit(
            target_type="inspection",
            target_id=str(inspection.pk),
            before=None,
            after={
                "claim_id": claim.claim_id,
                "number": inspection.number,
                "mode": inspection.mode,
            },
        )
        return _out(inspection)

    body: dict[str, Any] = {"claim_id": claim_id, **payload.model_dump()}
    return run_command(request, INSPECTION_START, body, idempotency_key, handle)
