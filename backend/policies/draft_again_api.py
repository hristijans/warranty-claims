"""Draft again: an Admin starts a new drafting run on a draft or in-review version."""

from django.http import HttpRequest, HttpResponse
from ninja import Router

from commands.errors import validation_error
from commands.service import CommandContext, register_command, run_command

from . import drafting, editor
from .clause_api import _locked
from .editor import ERRORS, IdempotencyKey, RuleSetEnvelope, RuleSetOut
from .models import DraftRun, DraftStatus

router = Router()

DRAFT_AGAIN = register_command("draft.again")


@router.post(
    "/policy-uploads/{upload_id}/draft-again",
    response={200: RuleSetEnvelope, **ERRORS},
    auth=editor.admin,
)
def draft_again(
    request: HttpRequest, upload_id: str, idempotency_key: IdempotencyKey = None
) -> HttpResponse:
    def handle(ctx: CommandContext) -> RuleSetOut:
        if not drafting.enabled():
            raise validation_error("Drafting is not turned on")
        upload, attempt, version, _text = _locked(upload_id)
        if version.status not in editor.EDITABLE:
            raise validation_error("Only a draft or a version in review can be drafted again")
        if DraftRun.objects.filter(version=version, status=DraftStatus.RUNNING).exists():
            raise validation_error("Drafting is already running")
        run = drafting.open_run(version, str(request.auth.pk), upload)
        ctx.audit(
            target_type="draft_run",
            target_id=run.run_id,
            before=None,
            after={"number": run.number, "status": run.status},
        )
        return editor.build(upload, attempt, version)

    return run_command(request, DRAFT_AGAIN, {"upload_id": upload_id}, idempotency_key, handle)
