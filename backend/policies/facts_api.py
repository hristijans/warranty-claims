"""Facts of a draft Policy Version's Rule Set."""

import uuid
from typing import Any

from django.http import HttpRequest, HttpResponse
from ninja import Router, Schema

from commands.errors import validation_error
from commands.service import CommandContext, register_command, run_command
from engine import Fact, FactType, Interval, RuleSet, content_hash

from . import editor
from . import ruleset as logic
from .editor import ERRORS, IdempotencyKey, RuleSetEnvelope, RuleSetOut

router = Router()

FACT_CREATE = register_command("fact.create")
FACT_UPDATE = register_command("fact.update")
FACT_DELETE = register_command("fact.delete")


class FactIn(Schema):
    name: str
    type: FactType
    unit: str | None = None
    valid_range: Interval | None = None
    options: list[str] = []


class FactEditIn(FactIn):
    expected_hash: str


def _dump(fact: Fact | None) -> dict[str, Any] | None:
    return (
        None
        if fact is None
        else {**fact.model_dump(mode="json"), "content_hash": content_hash(fact)}
    )


def _find(rule_set: RuleSet, fact_id: str) -> Fact:
    found = next((f for f in rule_set.facts if f.id == fact_id), None)
    if found is None:
        raise validation_error("Fact does not exist")
    return found


@router.post(
    "/policy-uploads/{upload_id}/facts",
    response={200: RuleSetEnvelope, **ERRORS},
    auth=editor.admin,
)
def create_fact(
    request: HttpRequest,
    upload_id: str,
    payload: FactIn,
    idempotency_key: IdempotencyKey = None,
) -> HttpResponse:
    def handle(ctx: CommandContext) -> RuleSetOut:
        upload, attempt, version, rule_set = editor.editable(upload_id)
        fact = logic.build_fact(
            f"f-{uuid.uuid4().hex[:12]}",
            payload.name,
            payload.type,
            payload.unit,
            payload.valid_range,
            payload.options,
        )
        logic.check_unique_name(rule_set.facts, fact)
        editor.save(version, rule_set.model_copy(update={"facts": (*rule_set.facts, fact)}))
        ctx.audit(target_type="fact", target_id=fact.id, before=None, after=_dump(fact))
        return editor.build(upload, attempt, version)

    return run_command(
        request,
        FACT_CREATE,
        {"upload_id": upload_id, **editor.body(payload)},
        idempotency_key,
        handle,
    )


@router.put(
    "/policy-uploads/{upload_id}/facts/{fact_id}",
    response={200: RuleSetEnvelope, **ERRORS},
    auth=editor.admin,
)
def update_fact(
    request: HttpRequest,
    upload_id: str,
    fact_id: str,
    payload: FactEditIn,
    idempotency_key: IdempotencyKey = None,
) -> HttpResponse:
    def handle(ctx: CommandContext) -> RuleSetOut:
        upload, attempt, version, rule_set = editor.editable(upload_id)
        old = _find(rule_set, fact_id)
        editor.check_unchanged(old, payload.expected_hash)
        new = logic.build_fact(
            old.id, payload.name, payload.type, payload.unit, payload.valid_range, payload.options
        )
        logic.check_unique_name(rule_set.facts, new)
        logic.check_fact_edit(rule_set, old, new)
        facts = tuple(new if f.id == old.id else f for f in rule_set.facts)
        editor.save(version, rule_set.model_copy(update={"facts": facts}))
        ctx.audit(target_type="fact", target_id=old.id, before=_dump(old), after=_dump(new))
        return editor.build(upload, attempt, version)

    body = {"upload_id": upload_id, "fact_id": fact_id, **editor.body(payload)}
    return run_command(request, FACT_UPDATE, body, idempotency_key, handle)


@router.delete(
    "/policy-uploads/{upload_id}/facts/{fact_id}",
    response={200: RuleSetEnvelope, **ERRORS},
    auth=editor.admin,
)
def delete_fact(
    request: HttpRequest,
    upload_id: str,
    fact_id: str,
    expected_hash: str,
    idempotency_key: IdempotencyKey = None,
) -> HttpResponse:
    def handle(ctx: CommandContext) -> RuleSetOut:
        upload, attempt, version, rule_set = editor.editable(upload_id)
        old = _find(rule_set, fact_id)
        editor.check_unchanged(old, expected_hash)
        used = logic.usage(rule_set, old.id)
        if used.total:
            raise logic.in_use(used.total)
        facts = tuple(f for f in rule_set.facts if f.id != old.id)
        editor.save(version, rule_set.model_copy(update={"facts": facts}))
        ctx.audit(target_type="fact", target_id=old.id, before=_dump(old), after=None)
        return editor.build(upload, attempt, version)

    body = {"upload_id": upload_id, "fact_id": fact_id, "expected_hash": expected_hash}
    return run_command(request, FACT_DELETE, body, idempotency_key, handle)
