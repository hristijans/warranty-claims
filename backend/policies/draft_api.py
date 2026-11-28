"""Save draft: the status step `draft -> in_review`; review work itself saves per row."""

from django.http import HttpRequest, HttpResponse
from ninja import Router, Schema

from commands.errors import CommandError, ErrorCode, validation_error
from commands.service import CommandContext, register_command, run_command

from . import editor
from .clause_api import _locked
from .editor import ERRORS, IdempotencyKey, RuleSetEnvelope, RuleSetOut
from .models import VersionStatus

router = Router()

POLICY_SAVE_DRAFT = register_command("policy.save_draft")


class SaveDraftIn(Schema):
    expected_status: str


@router.post(
    "/policy-uploads/{upload_id}/save-draft",
    response={200: RuleSetEnvelope, **ERRORS},
    auth=editor.admin,
)
def save_draft(
    request: HttpRequest,
    upload_id: str,
    payload: SaveDraftIn,
    idempotency_key: IdempotencyKey = None,
) -> HttpResponse:
    def handle(ctx: CommandContext) -> RuleSetOut:
        upload, attempt, version, _text = _locked(upload_id)
        if version.status not in editor.EDITABLE:
            raise validation_error(f"A version that is {version.status} cannot be saved as a draft")
        if payload.expected_status != version.status:
            raise CommandError(
                ErrorCode.STALE_BASE,
                "This policy changed status since you opened it. Refresh to see the latest.",
            )
        before = version.status
        version.status = VersionStatus.IN_REVIEW
        version.save(update_fields=["status"])
        ctx.audit(
            target_type="policy_version",
            target_id=str(version.pk),
            before={"status": before},
            after={"status": version.status},
        )
        return editor.build(upload, attempt, version)

    body = {"upload_id": upload_id, "expected_status": payload.expected_status}
    return run_command(request, POLICY_SAVE_DRAFT, body, idempotency_key, handle)
