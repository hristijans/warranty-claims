"""Approve and activate: one transaction that approves a version and repoints its pairs."""

from django.db import IntegrityError, transaction
from django.http import HttpRequest, HttpResponse
from django.utils import timezone
from ninja import Router, Schema

from commands.errors import CommandError, ErrorCode, validation_error
from commands.service import CommandContext, register_command, run_command

from . import editor
from . import ruleset as logic
from .approval import approval_check, coverage_token, current_coverage, pairs_of, rule_set_hash
from .clause_api import _locked
from .editor import ERRORS, IdempotencyKey, RuleSetEnvelope, RuleSetOut
from .models import PolicyCoverage, PolicyVersion, VersionStatus

router = Router()

POLICY_APPROVE = register_command("policy.approve")


class ApproveIn(Schema):
    expected_status: str
    rule_set_hash: str
    coverage_token: str


def _stale(message: str) -> CommandError:
    return CommandError(ErrorCode.STALE_BASE, message)


@router.post(
    "/policy-uploads/{upload_id}/approve",
    response={200: RuleSetEnvelope, **ERRORS},
    auth=editor.admin,
)
def approve(
    request: HttpRequest,
    upload_id: str,
    payload: ApproveIn,
    idempotency_key: IdempotencyKey = None,
) -> HttpResponse:
    def handle(ctx: CommandContext) -> RuleSetOut:
        upload, attempt, version, _text = _locked(upload_id)
        if payload.expected_status != version.status:
            raise _stale("This policy changed status since you opened it. Refresh to see it.")
        if version.status not in editor.EDITABLE:
            raise validation_error(f"A version that is {version.status} cannot be approved")
        if payload.rule_set_hash != rule_set_hash(version):
            raise _stale("The rules or questions changed since you opened this. Refresh first.")

        rule_set = logic.load(version.rule_set)
        check = approval_check(version, rule_set, str(upload.pk))
        if check.gates:
            raise validation_error(
                "Approval is blocked: " + "; ".join(g.label for g in check.gates) + "."
            )

        pairs = pairs_of(version)
        covered = current_coverage(pairs, lock=True)
        if payload.coverage_token != coverage_token(pairs, covered):
            raise CommandError(
                ErrorCode.PAIR_ALREADY_COVERED,
                "A brand and battery type was approved by someone else since you opened this.",
            )

        now = timezone.now()
        previous = sorted({v for v in covered.values() if v != version.pk})
        try:
            with transaction.atomic():
                for p in pairs:
                    key = (p.brand_id, p.type_id)
                    if key in covered:
                        PolicyCoverage.objects.filter(
                            brand_id=p.brand_id, battery_type_id=p.type_id
                        ).update(version=version, updated_at=now)
                    else:
                        PolicyCoverage.objects.create(
                            brand_id=p.brand_id,
                            battery_type_id=p.type_id,
                            version=version,
                            updated_at=now,
                        )
        except IntegrityError:
            raise CommandError(
                ErrorCode.PAIR_ALREADY_COVERED,
                "A brand and battery type was approved by someone else since you opened this.",
            ) from None

        archived: list[int] = []
        for old in PolicyVersion.objects.select_for_update().filter(pk__in=previous).order_by("pk"):
            if not PolicyCoverage.objects.filter(version=old).exists():
                old.status = VersionStatus.ARCHIVED
                old.archived_by = version
                old.archived_at = now
                old.save(update_fields=["status", "archived_by", "archived_at"])
                archived.append(old.pk)

        before = version.status
        version.status = VersionStatus.APPROVED
        version.approved_by = ctx.principal.id
        version.approved_at = now
        version.save(update_fields=["status", "approved_by", "approved_at"])
        ctx.audit(
            target_type="policy_version",
            target_id=str(version.pk),
            before={"status": before},
            after={
                "status": version.status,
                "approved_by": version.approved_by,
                "approved_at": now.isoformat(),
                "pairs": [{"brand": p.brand_id, "battery_type": p.type_id} for p in pairs],
                "archived_version_ids": archived,
            },
        )
        return editor.build(upload, attempt, version)

    body = {"upload_id": upload_id, **editor.body(payload)}
    return run_command(request, POLICY_APPROVE, body, idempotency_key, handle)
