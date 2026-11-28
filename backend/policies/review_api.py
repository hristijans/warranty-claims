"""Reviewed marks: an Admin checks one Rule or Question at a time against its source clause."""

from typing import Any

from django.http import HttpRequest, HttpResponse
from ninja import Router, Schema

from commands.errors import validation_error
from commands.service import CommandContext, register_command, run_command
from engine import RuleSet, content_hash

from . import editor
from .editor import ERRORS, IdempotencyKey, RuleSetEnvelope, RuleSetOut
from .models import ReviewMark

router = Router()

REVIEW_MARK = register_command("review.mark")
REVIEW_CLEAR = register_command("review.clear")


class MarkIn(Schema):
    expected_hash: str


def _item(rule_set: RuleSet, item_id: str) -> tuple[str, Any]:
    """The Rule or Question of this version with this id, with its kind."""
    for rule in rule_set.rules:
        if rule.id == item_id:
            return "rule", rule
    for question in rule_set.questions:
        if question.id == item_id:
            return "question", question
    raise validation_error("This item is not in the policy")


def _dump(mark: ReviewMark | None) -> dict[str, Any] | None:
    return None if mark is None else {"reviewed_hash": mark.reviewed_hash}


@router.put(
    "/policy-uploads/{upload_id}/review/{item_id}",
    response={200: RuleSetEnvelope, **ERRORS},
    auth=editor.admin,
)
def mark_reviewed(
    request: HttpRequest,
    upload_id: str,
    item_id: str,
    payload: MarkIn,
    idempotency_key: IdempotencyKey = None,
) -> HttpResponse:
    def handle(ctx: CommandContext) -> RuleSetOut:
        upload, attempt, version, rule_set = editor.editable(upload_id)
        kind, item = _item(rule_set, item_id)
        editor.check_unchanged(item, payload.expected_hash)
        before = ReviewMark.objects.filter(version=version, item_id=item_id).first()
        before_dump = _dump(before)
        mark, _ = ReviewMark.objects.update_or_create(
            version=version,
            item_id=item_id,
            defaults={
                "kind": kind,
                "reviewed_hash": content_hash(item),
                "marked_by": ctx.principal.id,
            },
        )
        ctx.audit(target_type=kind, target_id=item_id, before=before_dump, after=_dump(mark))
        return editor.build(upload, attempt, version)

    body = {"upload_id": upload_id, "item_id": item_id, **editor.body(payload)}
    return run_command(request, REVIEW_MARK, body, idempotency_key, handle)


@router.delete(
    "/policy-uploads/{upload_id}/review/{item_id}",
    response={200: RuleSetEnvelope, **ERRORS},
    auth=editor.admin,
)
def clear_reviewed(
    request: HttpRequest,
    upload_id: str,
    item_id: str,
    idempotency_key: IdempotencyKey = None,
) -> HttpResponse:
    def handle(ctx: CommandContext) -> RuleSetOut:
        upload, attempt, version, rule_set = editor.editable(upload_id)
        kind, _item_ = _item(rule_set, item_id)
        mark = ReviewMark.objects.filter(version=version, item_id=item_id).first()
        if mark is not None:
            ctx.audit(target_type=kind, target_id=item_id, before=_dump(mark), after=None)
            mark.delete()
        return editor.build(upload, attempt, version)

    body = {"upload_id": upload_id, "item_id": item_id}
    return run_command(request, REVIEW_CLEAR, body, idempotency_key, handle)
