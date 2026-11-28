"""Worklist flags on Rules and Questions, and acknowledgement of range findings.

Both are siblings of the Rule Set: they live in their own tables and never reach the engine.
"""

from typing import Any, Literal

from django.http import HttpRequest, HttpResponse
from django.utils import timezone
from ninja import Router, Schema

from commands.errors import ErrorEnvelope, validation_error
from commands.service import CommandContext, register_command, run_command

from . import editor
from . import ruleset as logic
from .editor import ERRORS, IdempotencyKey, RuleSetEnvelope, RuleSetOut
from .flags import Analysis, analyze
from .models import FindingAck, WorklistItem

router = Router()

WORKLIST_FLAG = register_command("worklist.flag")
WORKLIST_RESOLVE = register_command("worklist.resolve")
WORKLIST_REOPEN = register_command("worklist.reopen")
FINDING_ACKNOWLEDGE = register_command("finding.acknowledge")

MAX_NOTE = 300


class FlagIn(Schema):
    item_id: str
    note: str


class AckOut(Analysis):
    upload_id: str


class AckEnvelope(Schema):
    ok: Literal[True]
    result: AckOut


def _dump(w: WorklistItem) -> dict[str, Any]:
    return {"item_id": w.item_id, "note": w.note, "resolved": w.resolved}


def _flag(version: Any, flag_id: str) -> WorklistItem:
    found = (
        WorklistItem.objects.filter(version=version, pk=int(flag_id)).first()
        if flag_id.isascii() and flag_id.isdecimal() and len(flag_id) < 18
        else None
    )
    if found is None:
        raise validation_error("This flag is not in the policy")
    result: WorklistItem = found
    return result


@router.post(
    "/policy-uploads/{upload_id}/worklist",
    response={200: RuleSetEnvelope, **ERRORS},
    auth=editor.admin,
)
def flag_item(
    request: HttpRequest, upload_id: str, payload: FlagIn, idempotency_key: IdempotencyKey = None
) -> HttpResponse:
    def handle(ctx: CommandContext) -> RuleSetOut:
        upload, attempt, version, rule_set = editor.editable(upload_id)
        note = payload.note.strip()
        if not note:
            raise validation_error("Enter a note", "note")
        if "\x00" in note:
            raise validation_error("Remove the unsupported character", "note")
        if len(note) > MAX_NOTE:
            raise validation_error(f"Use at most {MAX_NOTE} characters", "note")
        kind = (
            "rule"
            if any(r.id == payload.item_id for r in rule_set.rules)
            else "question"
            if any(q.id == payload.item_id for q in rule_set.questions)
            else None
        )
        if kind is None:
            raise validation_error("This item is not in the policy")
        twin = WorklistItem.objects.filter(
            version=version, item_id=payload.item_id, note=note, resolved=False
        ).first()
        if twin is not None:  # a double submit: the same open flag already exists
            return editor.build(upload, attempt, version)
        item = WorklistItem.objects.create(
            version=version,
            item_id=payload.item_id,
            kind=kind,
            note=note,
            created_by=ctx.principal.id,
        )
        ctx.audit(target_type="worklist", target_id=str(item.pk), before=None, after=_dump(item))
        return editor.build(upload, attempt, version)

    body = {"upload_id": upload_id, **editor.body(payload)}
    return run_command(request, WORKLIST_FLAG, body, idempotency_key, handle)


def _set_resolved(
    request: HttpRequest, upload_id: str, flag_id: str, key: str | None, resolved: bool
) -> HttpResponse:
    def handle(ctx: CommandContext) -> RuleSetOut:
        upload, attempt, version, _rule_set = editor.editable(upload_id)
        item = _flag(version, flag_id)
        if item.resolved != resolved:
            before = _dump(item)
            item.resolved = resolved
            item.resolved_by = ctx.principal.id if resolved else ""
            item.resolved_at = timezone.now() if resolved else None
            item.save(update_fields=["resolved", "resolved_by", "resolved_at"])
            ctx.audit(
                target_type="worklist", target_id=str(item.pk), before=before, after=_dump(item)
            )
        return editor.build(upload, attempt, version)

    command = WORKLIST_RESOLVE if resolved else WORKLIST_REOPEN
    return run_command(request, command, {"upload_id": upload_id, "flag_id": flag_id}, key, handle)


@router.post(
    "/policy-uploads/{upload_id}/worklist/{flag_id}/resolve",
    response={200: RuleSetEnvelope, **ERRORS},
    auth=editor.admin,
)
def resolve_flag(
    request: HttpRequest, upload_id: str, flag_id: str, idempotency_key: IdempotencyKey = None
) -> HttpResponse:
    return _set_resolved(request, upload_id, flag_id, idempotency_key, True)


@router.post(
    "/policy-uploads/{upload_id}/worklist/{flag_id}/reopen",
    response={200: RuleSetEnvelope, **ERRORS},
    auth=editor.admin,
)
def reopen_flag(
    request: HttpRequest, upload_id: str, flag_id: str, idempotency_key: IdempotencyKey = None
) -> HttpResponse:
    return _set_resolved(request, upload_id, flag_id, idempotency_key, False)


@router.put(
    "/policy-uploads/{upload_id}/range-findings/{finding_id}/acknowledge",
    response={200: AckEnvelope, 403: ErrorEnvelope, 422: ErrorEnvelope},
    auth=editor.admin,
)
def acknowledge_finding(
    request: HttpRequest, upload_id: str, finding_id: str, idempotency_key: IdempotencyKey = None
) -> HttpResponse:
    def handle(ctx: CommandContext) -> AckOut:
        upload, _attempt, version, rule_set = editor.editable(upload_id)
        current = {f.finding_id for f in analyze(version, rule_set).findings}
        if finding_id not in current:
            raise validation_error("This finding is not reported any more")
        # An acknowledgement belongs to the finding as it is now: drop those of findings that
        # are gone, so a finding that comes back later is open again.
        FindingAck.objects.filter(version=version).exclude(finding_id__in=current).delete()
        _, created = FindingAck.objects.get_or_create(
            version=version,
            finding_id=finding_id,
            defaults={"acknowledged_by": ctx.principal.id},
        )
        if created:
            ctx.audit(
                target_type="finding",
                target_id=finding_id,
                before=None,
                after={"acknowledged": True},
            )
        return AckOut(
            upload_id=str(upload.pk), **dict(analyze(version, logic.load(version.rule_set)))
        )

    return run_command(
        request,
        FINDING_ACKNOWLEDGE,
        {"upload_id": upload_id, "finding_id": finding_id},
        idempotency_key,
        handle,
    )
