"""Read-only views of a Rule Set: the editor's read model and its range findings."""

from typing import Any, Literal

from django.http import HttpRequest
from ninja import Router, Schema

from commands.errors import ErrorEnvelope

from . import editor
from . import ruleset as logic
from .approval import ApprovalCheck, approval_check
from .editor import RuleSetEnvelope
from .flags import Analysis, analyze

router = Router()


class FindingsOut(Analysis):
    upload_id: str


class FindingsEnvelope(Schema):
    ok: Literal[True] = True
    result: FindingsOut


@router.get(
    "/policy-uploads/{upload_id}/range-findings",
    response={200: FindingsEnvelope, 403: ErrorEnvelope, 422: ErrorEnvelope},
    auth=editor.admin,
)
def get_range_findings(request: HttpRequest, upload_id: str) -> dict[str, Any]:
    """Read-only: recomputed from the stored Rule Set on every call; nothing is written."""
    upload, _attempt, version = editor.ready_rule_set(upload_id)
    analysis = analyze(version, logic.load(version.rule_set))
    return {"ok": True, "result": FindingsOut(upload_id=str(upload.pk), **dict(analysis))}


@router.get(
    "/policy-uploads/{upload_id}/rule-set",
    response={200: RuleSetEnvelope, 403: ErrorEnvelope, 422: ErrorEnvelope},
    auth=editor.admin,
)
def get_rule_set(request: HttpRequest, upload_id: str) -> dict[str, Any]:
    return {"ok": True, "result": editor.read_model(upload_id)}


class ApprovalEnvelope(Schema):
    ok: Literal[True] = True
    result: ApprovalCheck


@router.get(
    "/policy-uploads/{upload_id}/approval-check",
    response={200: ApprovalEnvelope, 403: ErrorEnvelope, 422: ErrorEnvelope},
    auth=editor.admin,
)
def get_approval_check(request: HttpRequest, upload_id: str) -> dict[str, Any]:
    """Read-only: what still blocks approval, recomputed from stored state on every call."""
    upload, _attempt, version = editor.ready_rule_set(upload_id)
    return {
        "ok": True,
        "result": approval_check(version, logic.load(version.rule_set), str(upload.pk)),
    }
