"""Rules of a draft Policy Version's Rule Set."""

import uuid
from typing import Any

from django.http import HttpRequest, HttpResponse
from ninja import Router, Schema
from pydantic import Field, ValidationError

from commands.errors import validation_error
from commands.service import CommandContext, register_command, run_command
from engine import Condition, Outcome, Rule, RuleSet, content_hash
from policies.models import ReviewMark, UploadAttempt, WorklistItem

from . import editor
from . import ruleset as logic
from .editor import ERRORS, IdempotencyKey, RuleSetEnvelope, RuleSetOut

router = Router()

RULE_CREATE = register_command("rule.create")
RULE_UPDATE = register_command("rule.update")
RULE_DELETE = register_command("rule.delete")


class RuleIn(Schema):
    condition: Condition
    outcome: Outcome
    priority: int = Field(default=0, ge=-1_000_000, le=1_000_000)
    clause_id: str


class RuleEditIn(RuleIn):
    expected_hash: str


def _dump(rule: Rule | None) -> dict[str, Any] | None:
    if rule is None:
        return None
    return {**rule.model_dump(mode="json"), "content_hash": content_hash(rule)}


def _find(rule_set: RuleSet, rule_id: str) -> Rule:
    found = next((r for r in rule_set.rules if r.id == rule_id), None)
    if found is None:
        raise validation_error("Rule does not exist")
    return found


def _make(rule_id: str, rule_set: RuleSet, attempt: UploadAttempt, payload: RuleIn) -> Rule:
    logic.require_flat(payload.condition)
    logic.check_rule_terms(rule_set, payload.condition)
    source = editor.source_clause(attempt, payload.clause_id)
    try:
        return Rule(
            id=rule_id,
            condition=payload.condition,
            outcome=payload.outcome,
            priority=payload.priority,
            source_clause=source,
        )
    except ValidationError as exc:
        raise validation_error(logic.first_error(exc)) from None


@router.post(
    "/policy-uploads/{upload_id}/rules",
    response={200: RuleSetEnvelope, **ERRORS},
    auth=editor.admin,
)
def create_rule(
    request: HttpRequest,
    upload_id: str,
    payload: RuleIn,
    idempotency_key: IdempotencyKey = None,
) -> HttpResponse:
    def handle(ctx: CommandContext) -> RuleSetOut:
        upload, attempt, version, rule_set = editor.editable(upload_id)
        rule = _make(f"r-{uuid.uuid4().hex[:12]}", rule_set, attempt, payload)
        editor.save(version, rule_set.model_copy(update={"rules": (*rule_set.rules, rule)}))
        ctx.audit(target_type="rule", target_id=rule.id, before=None, after=_dump(rule))
        return editor.build(upload, attempt, version)

    return run_command(
        request,
        RULE_CREATE,
        {"upload_id": upload_id, **editor.body(payload)},
        idempotency_key,
        handle,
    )


@router.put(
    "/policy-uploads/{upload_id}/rules/{rule_id}",
    response={200: RuleSetEnvelope, **ERRORS},
    auth=editor.admin,
)
def update_rule(
    request: HttpRequest,
    upload_id: str,
    rule_id: str,
    payload: RuleEditIn,
    idempotency_key: IdempotencyKey = None,
) -> HttpResponse:
    def handle(ctx: CommandContext) -> RuleSetOut:
        upload, attempt, version, rule_set = editor.editable(upload_id)
        old = _find(rule_set, rule_id)
        editor.check_unchanged(old, payload.expected_hash)
        new = _make(old.id, rule_set, attempt, payload)
        rules = tuple(new if r.id == old.id else r for r in rule_set.rules)
        editor.save(version, rule_set.model_copy(update={"rules": rules}))
        ctx.audit(target_type="rule", target_id=old.id, before=_dump(old), after=_dump(new))
        return editor.build(upload, attempt, version)

    body = {"upload_id": upload_id, "rule_id": rule_id, **editor.body(payload)}
    return run_command(request, RULE_UPDATE, body, idempotency_key, handle)


@router.delete(
    "/policy-uploads/{upload_id}/rules/{rule_id}",
    response={200: RuleSetEnvelope, **ERRORS},
    auth=editor.admin,
)
def delete_rule(
    request: HttpRequest,
    upload_id: str,
    rule_id: str,
    expected_hash: str,
    idempotency_key: IdempotencyKey = None,
) -> HttpResponse:
    def handle(ctx: CommandContext) -> RuleSetOut:
        upload, attempt, version, rule_set = editor.editable(upload_id)
        old = _find(rule_set, rule_id)
        editor.check_unchanged(old, expected_hash)
        rules = tuple(r for r in rule_set.rules if r.id != old.id)
        ReviewMark.objects.filter(version=version, item_id=old.id).delete()
        WorklistItem.objects.filter(version=version, item_id=old.id, kind="rule").delete()
        editor.save(version, rule_set.model_copy(update={"rules": rules}))
        ctx.audit(target_type="rule", target_id=old.id, before=_dump(old), after=None)
        return editor.build(upload, attempt, version)

    body = {"upload_id": upload_id, "rule_id": rule_id, "expected_hash": expected_hash}
    return run_command(request, RULE_DELETE, body, idempotency_key, handle)
