"""Guidance Text: a clause kept as wording for technicians. Never part of the engine's Rule Set."""

from typing import Any, Literal

from django.db import transaction
from django.http import HttpRequest, HttpResponse
from ninja import Router, Schema

from commands.errors import ErrorEnvelope, validation_error
from commands.service import CommandContext, register_command, run_command

from . import editor
from .clause_api import SourceEnvelope, _build, _clause, _ensure_clauses, _locked, _text
from .models import Clause, GuidanceText, PolicyVersion

router = Router()

GUIDANCE_KEEP = register_command("guidance.keep")
GUIDANCE_REMOVE = register_command("guidance.remove")

ERRORS: dict[int | tuple[int, ...], Any] = {403: ErrorEnvelope, 422: ErrorEnvelope}


class GuidanceOut(Schema):
    clause_id: str
    label: str
    page: int
    text: str


class GuidanceList(Schema):
    upload_id: str
    guidance: list[GuidanceOut]


class GuidanceEnvelope(Schema):
    ok: Literal[True]
    result: GuidanceList


def _existing(version: PolicyVersion, clause: Clause) -> GuidanceText | None:
    found: GuidanceText | None = GuidanceText.objects.filter(
        version=version, char_start=clause.char_start, char_end=clause.char_end
    ).first()
    return found


def _dump(item: GuidanceText | None) -> dict[str, Any] | None:
    if item is None:
        return None
    return {
        "document_id": item.document_id,
        "char_start": item.char_start,
        "char_end": item.char_end,
    }


@router.post(
    "/policy-uploads/{upload_id}/clauses/{clause_id}/guidance",
    response={200: SourceEnvelope, **ERRORS},
    auth=editor.admin,
)
def keep_guidance(
    request: HttpRequest,
    upload_id: str,
    clause_id: str,
    idempotency_key: editor.IdempotencyKey = None,
) -> HttpResponse:
    def handle(ctx: CommandContext) -> Any:
        upload, attempt, version, text = _locked(upload_id)
        if version.status not in editor.EDITABLE:
            raise validation_error("Only a draft or a version in review can be edited")
        clause = _clause(attempt, clause_id)
        if _existing(version, clause) is not None:
            raise validation_error("This clause is already kept as guidance")
        item = GuidanceText.objects.create(
            version=version,
            document_id=str(upload.pk),
            char_start=clause.char_start,
            char_end=clause.char_end,
            created_by=ctx.principal.id,
        )
        ctx.audit(target_type="guidance", target_id=str(item.pk), before=None, after=_dump(item))
        return _build(upload, attempt, version, text)

    body = {"upload_id": upload_id, "clause_id": clause_id}
    return run_command(request, GUIDANCE_KEEP, body, idempotency_key, handle)


@router.delete(
    "/policy-uploads/{upload_id}/clauses/{clause_id}/guidance",
    response={200: SourceEnvelope, **ERRORS},
    auth=editor.admin,
)
def remove_guidance(
    request: HttpRequest,
    upload_id: str,
    clause_id: str,
    idempotency_key: editor.IdempotencyKey = None,
) -> HttpResponse:
    def handle(ctx: CommandContext) -> Any:
        upload, attempt, version, text = _locked(upload_id)
        if version.status not in editor.EDITABLE:
            raise validation_error("Only a draft or a version in review can be edited")
        clause = _clause(attempt, clause_id)
        item = _existing(version, clause)
        if item is not None:
            before, pk = _dump(item), item.pk
            item.delete()
            ctx.audit(target_type="guidance", target_id=str(pk), before=before, after=None)
        return _build(upload, attempt, version, text)

    body = {"upload_id": upload_id, "clause_id": clause_id}
    return run_command(request, GUIDANCE_REMOVE, body, idempotency_key, handle)


@router.get(
    "/policy-uploads/{upload_id}/guidance",
    response={200: GuidanceEnvelope, 403: ErrorEnvelope},
    auth=editor.admin,
)
def list_guidance(request: HttpRequest, upload_id: str) -> dict[str, Any]:
    with transaction.atomic():
        upload, attempt, version = editor.ready_rule_set(upload_id)
        text = _text(attempt)
        _ensure_clauses(attempt, text)
        built = _build(upload, attempt, version, text)
    kept = [c for c in built.clauses if c.guidance]
    return {
        "ok": True,
        "result": GuidanceList(
            upload_id=str(upload.pk),
            guidance=[
                GuidanceOut(clause_id=c.id, label=c.label, page=c.page, text=c.text) for c in kept
            ],
        ),
    }
