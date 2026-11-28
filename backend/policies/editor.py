"""What the Rule Set editor endpoints share: read model, locked draft access, stale-edit check."""

from typing import Annotated, Any, Literal

from django.db import transaction
from django.http import Http404
from ninja import Header, Schema

from accounts.models import ROLE_ADMIN
from accounts.permissions import require_role
from commands.errors import CommandError, ErrorCode, ErrorEnvelope, validation_error
from engine import (
    Condition,
    FactType,
    Interval,
    Outcome,
    RuleSet,
    SourceClause,
    content_hash,
)

from . import ruleset as logic
from .clause_api import _clause, _ensure_clauses, _locked, _ready_attempt, _text
from .common import _parse_id
from .models import Clause, PolicyUpload, PolicyVersion, UploadAttempt, VersionStatus

__all__ = [
    "ERRORS",
    "ClauseRef",
    "FactOut",
    "IdempotencyKey",
    "QuestionOut",
    "RuleOut",
    "RuleSetEnvelope",
    "RuleSetOut",
    "admin",
    "body",
    "build",
    "check_unchanged",
    "editable",
    "ready_rule_set",
    "save",
    "source_clause",
]

admin = require_role(ROLE_ADMIN)

IdempotencyKey = Annotated[str | None, Header(alias="Idempotency-Key")]

ERRORS: dict[int | tuple[int, ...], Any] = {
    403: ErrorEnvelope,
    409: ErrorEnvelope,
    422: ErrorEnvelope,
}


class FactOut(Schema):
    id: str
    name: str
    type: FactType
    unit: str | None
    valid_range: Interval | None
    options: list[str]
    used_by: int
    asked: bool
    content_hash: str


class ClauseRef(Schema):
    id: str
    label: str


class RuleOut(Schema):
    id: str
    condition: Condition
    outcome: Outcome
    priority: int
    summary: str
    content_hash: str
    source_clause: SourceClause
    clause: ClauseRef | None


class QuestionOut(Schema):
    id: str
    text: str
    order: int
    fact_id: str
    fact_name: str
    answer_type: str
    unit: str | None
    valid_range: Interval | None
    options: list[str]
    trigger: Condition | None
    trigger_summary: str | None
    content_hash: str
    source_clause: SourceClause
    clause: ClauseRef | None


class RuleSetOut(Schema):
    upload_id: str
    version_id: str
    version_status: str
    editable: bool
    facts: list[FactOut]
    rules: list[RuleOut]
    questions: list[QuestionOut]


class RuleSetEnvelope(Schema):
    ok: Literal[True]
    result: RuleSetOut


def build(upload: PolicyUpload, attempt: UploadAttempt, version: PolicyVersion) -> RuleSetOut:
    rule_set = logic.load(version.rule_set)
    by_span = {(c.char_start, c.char_end): c for c in Clause.objects.filter(attempt=attempt)}
    asked = {q.fact_id for q in rule_set.questions}

    def clause_of(source: SourceClause) -> ClauseRef | None:
        found = by_span.get((source.char_start, source.char_end))
        return ClauseRef(id=str(found.pk), label=f"C{found.label}") if found else None

    facts_by_id = {f.id: f for f in rule_set.facts}
    return RuleSetOut(
        upload_id=str(upload.pk),
        version_id=str(version.pk),
        version_status=version.status,
        editable=version.status == VersionStatus.DRAFT,
        facts=[
            FactOut(
                id=f.id,
                name=f.name,
                type=f.type,
                unit=f.unit,
                valid_range=f.valid_range,
                options=list(f.options),
                used_by=logic.usage(rule_set, f.id).total,
                asked=f.id in asked,
                content_hash=content_hash(f),
            )
            for f in rule_set.facts
        ],
        rules=[
            RuleOut(
                id=r.id,
                condition=r.condition,
                outcome=r.outcome,
                priority=r.priority,
                summary=logic.summarize(rule_set, r.condition),
                content_hash=content_hash(r),
                source_clause=r.source_clause,
                clause=clause_of(r.source_clause),
            )
            for r in rule_set.rules
        ],
        questions=[
            QuestionOut(
                id=q.id,
                text=q.text,
                order=q.order,
                fact_id=q.fact_id,
                fact_name=facts_by_id[q.fact_id].name,
                answer_type=logic.ANSWER_TYPES[facts_by_id[q.fact_id].type],
                unit=facts_by_id[q.fact_id].unit,
                valid_range=facts_by_id[q.fact_id].valid_range,
                options=list(facts_by_id[q.fact_id].options),
                trigger=q.trigger,
                trigger_summary=logic.summarize(rule_set, q.trigger) if q.trigger else None,
                content_hash=content_hash(q),
                source_clause=q.source_clause,
                clause=clause_of(q.source_clause),
            )
            for q in logic.questions_ordered(rule_set)
        ],
    )


def ready_rule_set(upload_id: str) -> tuple[PolicyUpload, UploadAttempt, PolicyVersion]:
    upload = PolicyUpload.objects.filter(
        pk=_parse_id(upload_id, "Upload"), deleted_at__isnull=True
    ).first()
    if upload is None:
        raise Http404
    attempt = _ready_attempt(upload)
    return upload, attempt, PolicyVersion.objects.get(upload=upload)


def read_model(upload_id: str) -> RuleSetOut:
    with transaction.atomic():
        upload, attempt, version = ready_rule_set(upload_id)
        _ensure_clauses(attempt, _text(attempt))
        return build(upload, attempt, version)


def editable(upload_id: str) -> tuple[PolicyUpload, UploadAttempt, PolicyVersion, RuleSet]:
    upload, attempt, version, _text_ = _locked(upload_id)
    if version.status != VersionStatus.DRAFT:
        raise validation_error("Only a draft can be edited")
    return upload, attempt, version, logic.load(version.rule_set)


def save(version: PolicyVersion, rule_set: RuleSet) -> None:
    logic.check(rule_set)
    version.rule_set = logic.dump(rule_set)
    version.save(update_fields=["rule_set"])


def check_unchanged(current: Any, expected_hash: str) -> None:
    """Refuse an edit made from a stale view: the item changed since the client read it."""
    if content_hash(current) != expected_hash:
        raise CommandError(
            ErrorCode.STALE_BASE,
            "This was changed by someone else. Reload to see the latest version.",
        )


def body(payload: Schema) -> dict[str, Any]:
    return payload.model_dump(mode="json")


def source_clause(attempt: UploadAttempt, clause_id: str) -> SourceClause:
    try:
        clause = _clause(attempt, clause_id)
    except CommandError:
        raise validation_error("Choose a source clause", "clause_id") from None
    # The upload id outlives re-upload (only a failed upload can be uploaded again, and it has
    # no Rules yet), so links keep resolving.
    return SourceClause(
        document_id=str(attempt.upload_id), char_start=clause.char_start, char_end=clause.char_end
    )
