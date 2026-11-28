"""Facts and Rules of a draft Policy Version's Rule Set."""

import uuid
from typing import Annotated, Any, Literal

from django.db import transaction
from django.http import Http404, HttpRequest, HttpResponse
from ninja import Header, Router, Schema
from pydantic import Field, ValidationError

from accounts.models import ROLE_ADMIN
from accounts.permissions import require_role
from commands.errors import CommandError, ErrorCode, ErrorEnvelope, InUseDetails, validation_error
from commands.service import CommandContext, register_command, run_command
from engine import (
    Condition,
    Fact,
    FactType,
    Interval,
    Outcome,
    Question,
    Rule,
    RuleSet,
    SourceClause,
    content_hash,
    find_range_findings,
)

from . import ruleset as logic
from .clause_api import _clause, _ensure_clauses, _locked, _ready_attempt, _text
from .common import _parse_id
from .models import Clause, PolicyUpload, PolicyVersion, UploadAttempt, VersionStatus

router = Router()
_admin = require_role(ROLE_ADMIN)

QUESTION_CREATE = register_command("question.create")
QUESTION_UPDATE = register_command("question.update")
QUESTION_DELETE = register_command("question.delete")
QUESTION_MOVE = register_command("question.move")
FACT_CREATE = register_command("fact.create")
FACT_UPDATE = register_command("fact.update")
FACT_DELETE = register_command("fact.delete")
RULE_CREATE = register_command("rule.create")
RULE_UPDATE = register_command("rule.update")
RULE_DELETE = register_command("rule.delete")

_ERRORS: dict[int | tuple[int, ...], Any] = {
    403: ErrorEnvelope,
    409: ErrorEnvelope,
    422: ErrorEnvelope,
}


class FactIn(Schema):
    name: str
    type: FactType
    unit: str | None = None
    valid_range: Interval | None = None
    options: list[str] = []


class RuleIn(Schema):
    condition: Condition
    outcome: Outcome
    priority: int = Field(default=0, ge=-1_000_000, le=1_000_000)
    clause_id: str


class FactOut(Schema):
    id: str
    name: str
    type: FactType
    unit: str | None
    valid_range: Interval | None
    options: list[str]
    used_by: int
    asked: bool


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


class QuestionIn(Schema):
    text: str
    fact_id: str
    trigger: Condition | None = None
    clause_id: str


class QuestionEditIn(Schema):
    text: str
    trigger: Condition | None = None
    clause_id: str


class MoveIn(Schema):
    direction: Literal["up", "down"]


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


class FindingRule(Schema):
    id: str
    summary: str


class FindingOut(Schema):
    finding_id: str
    kind: Literal["gap", "overlap"]
    fact_id: str
    fact_name: str
    unit: str | None
    interval: Interval
    rules: list[FindingRule]


class FindingsOut(Schema):
    upload_id: str
    findings: list[FindingOut]


class FindingsEnvelope(Schema):
    ok: Literal[True] = True
    result: FindingsOut


class RuleSetEnvelope(Schema):
    ok: Literal[True]
    result: RuleSetOut


def _build(upload: PolicyUpload, attempt: UploadAttempt, version: PolicyVersion) -> RuleSetOut:
    rule_set = logic.load(version.rule_set)
    by_span = {(c.char_start, c.char_end): c for c in Clause.objects.filter(attempt=attempt)}
    asked = {q.fact_id for q in rule_set.questions}
    rules: list[RuleOut] = []
    for r in rule_set.rules:
        found = by_span.get((r.source_clause.char_start, r.source_clause.char_end))
        rules.append(
            RuleOut(
                id=r.id,
                condition=r.condition,
                outcome=r.outcome,
                priority=r.priority,
                summary=logic.summarize(rule_set, r.condition),
                content_hash=content_hash(r),
                source_clause=r.source_clause,
                clause=ClauseRef(id=str(found.pk), label=f"C{found.label}") if found else None,
            )
        )
    facts_by_id = {f.id: f for f in rule_set.facts}
    questions: list[QuestionOut] = []
    for q in logic.questions_ordered(rule_set):
        found = by_span.get((q.source_clause.char_start, q.source_clause.char_end))
        fact = facts_by_id[q.fact_id]
        questions.append(
            QuestionOut(
                id=q.id,
                text=q.text,
                order=q.order,
                fact_id=fact.id,
                fact_name=fact.name,
                answer_type=logic.ANSWER_TYPES[fact.type],
                unit=fact.unit,
                valid_range=fact.valid_range,
                options=list(fact.options),
                trigger=q.trigger,
                trigger_summary=logic.summarize(rule_set, q.trigger) if q.trigger else None,
                content_hash=content_hash(q),
                source_clause=q.source_clause,
                clause=ClauseRef(id=str(found.pk), label=f"C{found.label}") if found else None,
            )
        )
    return RuleSetOut(
        questions=questions,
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
            )
            for f in rule_set.facts
        ],
        rules=rules,
    )


@router.get(
    "/policy-uploads/{upload_id}/range-findings",
    response={200: FindingsEnvelope, 403: ErrorEnvelope, 422: ErrorEnvelope},
    auth=_admin,
)
def get_range_findings(request: HttpRequest, upload_id: str) -> dict[str, Any]:
    """Read-only: recomputed from the stored Rule Set on every call; nothing is written."""
    upload = PolicyUpload.objects.filter(
        pk=_parse_id(upload_id, "Upload"), deleted_at__isnull=True
    ).first()
    if upload is None:
        raise Http404
    _ready_attempt(upload)
    rule_set = logic.load(PolicyVersion.objects.get(upload=upload).rule_set)
    facts = {f.id: f for f in rule_set.facts}
    summaries: dict[str, str] = {}

    def summary(rid: str) -> str:
        if rid not in summaries:
            rule = next(r for r in rule_set.rules if r.id == rid)
            summaries[rid] = logic.summarize(rule_set, rule.condition)
        return summaries[rid]

    out = [
        FindingOut(
            finding_id=f.finding_id,
            kind=f.kind,
            fact_id=f.fact_id,
            fact_name=facts[f.fact_id].name,
            unit=facts[f.fact_id].unit,
            interval=f.interval,
            rules=[FindingRule(id=rid, summary=summary(rid)) for rid in f.rule_ids],
        )
        for f in find_range_findings(rule_set)
    ]
    return {"ok": True, "result": FindingsOut(upload_id=str(upload.pk), findings=out)}


@router.get(
    "/policy-uploads/{upload_id}/rule-set",
    response={200: RuleSetEnvelope, 403: ErrorEnvelope, 422: ErrorEnvelope},
    auth=_admin,
)
def get_rule_set(request: HttpRequest, upload_id: str) -> dict[str, Any]:
    with transaction.atomic():
        upload = PolicyUpload.objects.filter(
            pk=_parse_id(upload_id, "Upload"), deleted_at__isnull=True
        ).first()
        if upload is None:
            raise Http404
        attempt = _ready_attempt(upload)
        version = PolicyVersion.objects.get(upload=upload)
        _ensure_clauses(attempt, _text(attempt))
        return {"ok": True, "result": _build(upload, attempt, version)}


def _editable(upload_id: str) -> tuple[PolicyUpload, UploadAttempt, PolicyVersion, RuleSet]:
    upload, attempt, version, _text_ = _locked(upload_id)
    if version.status != VersionStatus.DRAFT:
        raise validation_error("Only a draft can be edited")
    return upload, attempt, version, logic.load(version.rule_set)


def _save(version: PolicyVersion, rule_set: RuleSet) -> None:
    logic.check(rule_set)
    version.rule_set = logic.dump(rule_set)
    version.save(update_fields=["rule_set"])


def _fact_dump(fact: Fact | None) -> dict[str, Any] | None:
    return None if fact is None else fact.model_dump(mode="json")


def _rule_dump(rule: Rule | None) -> dict[str, Any] | None:
    if rule is None:
        return None
    return {**rule.model_dump(mode="json"), "content_hash": content_hash(rule)}


def _find_fact(rule_set: RuleSet, fact_id: str) -> Fact:
    found = next((f for f in rule_set.facts if f.id == fact_id), None)
    if found is None:
        raise validation_error("Fact does not exist")
    return found


def _find_rule(rule_set: RuleSet, rule_id: str) -> Rule:
    found = next((r for r in rule_set.rules if r.id == rule_id), None)
    if found is None:
        raise validation_error("Rule does not exist")
    return found


def _body(payload: Schema) -> dict[str, Any]:
    return payload.model_dump(mode="json")


@router.post(
    "/policy-uploads/{upload_id}/facts", response={200: RuleSetEnvelope, **_ERRORS}, auth=_admin
)
def create_fact(
    request: HttpRequest,
    upload_id: str,
    payload: FactIn,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> HttpResponse:
    def handle(ctx: CommandContext) -> RuleSetOut:
        upload, attempt, version, rule_set = _editable(upload_id)
        fact = logic.build_fact(
            f"f-{uuid.uuid4().hex[:12]}",
            payload.name,
            payload.type,
            payload.unit,
            payload.valid_range,
            payload.options,
        )
        logic.check_unique_name(rule_set.facts, fact)
        _save(version, rule_set.model_copy(update={"facts": (*rule_set.facts, fact)}))
        ctx.audit(target_type="fact", target_id=fact.id, before=None, after=_fact_dump(fact))
        return _build(upload, attempt, version)

    return run_command(
        request, FACT_CREATE, {"upload_id": upload_id, **_body(payload)}, idempotency_key, handle
    )


@router.put(
    "/policy-uploads/{upload_id}/facts/{fact_id}",
    response={200: RuleSetEnvelope, **_ERRORS},
    auth=_admin,
)
def update_fact(
    request: HttpRequest,
    upload_id: str,
    fact_id: str,
    payload: FactIn,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> HttpResponse:
    def handle(ctx: CommandContext) -> RuleSetOut:
        upload, attempt, version, rule_set = _editable(upload_id)
        old = _find_fact(rule_set, fact_id)
        new = logic.build_fact(
            old.id, payload.name, payload.type, payload.unit, payload.valid_range, payload.options
        )
        logic.check_unique_name(rule_set.facts, new)
        logic.check_fact_edit(rule_set, old, new)
        facts = tuple(new if f.id == old.id else f for f in rule_set.facts)
        _save(version, rule_set.model_copy(update={"facts": facts}))
        ctx.audit(
            target_type="fact", target_id=old.id, before=_fact_dump(old), after=_fact_dump(new)
        )
        return _build(upload, attempt, version)

    body = {"upload_id": upload_id, "fact_id": fact_id, **_body(payload)}
    return run_command(request, FACT_UPDATE, body, idempotency_key, handle)


@router.delete(
    "/policy-uploads/{upload_id}/facts/{fact_id}",
    response={200: RuleSetEnvelope, **_ERRORS},
    auth=_admin,
)
def delete_fact(
    request: HttpRequest,
    upload_id: str,
    fact_id: str,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> HttpResponse:
    def handle(ctx: CommandContext) -> RuleSetOut:
        upload, attempt, version, rule_set = _editable(upload_id)
        old = _find_fact(rule_set, fact_id)
        used = logic.usage(rule_set, old.id)
        if used.total:
            raise logic.in_use(used.total)
        facts = tuple(f for f in rule_set.facts if f.id != old.id)
        _save(version, rule_set.model_copy(update={"facts": facts}))
        ctx.audit(target_type="fact", target_id=old.id, before=_fact_dump(old), after=None)
        return _build(upload, attempt, version)

    return run_command(
        request, FACT_DELETE, {"upload_id": upload_id, "fact_id": fact_id}, idempotency_key, handle
    )


def _source_clause(attempt: UploadAttempt, clause_id: str) -> SourceClause:
    try:
        clause = _clause(attempt, clause_id)
    except CommandError:
        raise validation_error("Choose a source clause", "clause_id") from None
    return SourceClause(
        document_id=str(attempt.pk), char_start=clause.char_start, char_end=clause.char_end
    )


def _make_rule(rule_id: str, rule_set: RuleSet, attempt: UploadAttempt, payload: RuleIn) -> Rule:
    logic.require_flat(payload.condition)
    logic.check_rule_terms(rule_set, payload.condition)
    source = _source_clause(attempt, payload.clause_id)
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
    "/policy-uploads/{upload_id}/rules", response={200: RuleSetEnvelope, **_ERRORS}, auth=_admin
)
def create_rule(
    request: HttpRequest,
    upload_id: str,
    payload: RuleIn,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> HttpResponse:
    def handle(ctx: CommandContext) -> RuleSetOut:
        upload, attempt, version, rule_set = _editable(upload_id)
        rule = _make_rule(f"r-{uuid.uuid4().hex[:12]}", rule_set, attempt, payload)
        _save(version, rule_set.model_copy(update={"rules": (*rule_set.rules, rule)}))
        ctx.audit(target_type="rule", target_id=rule.id, before=None, after=_rule_dump(rule))
        return _build(upload, attempt, version)

    return run_command(
        request, RULE_CREATE, {"upload_id": upload_id, **_body(payload)}, idempotency_key, handle
    )


@router.put(
    "/policy-uploads/{upload_id}/rules/{rule_id}",
    response={200: RuleSetEnvelope, **_ERRORS},
    auth=_admin,
)
def update_rule(
    request: HttpRequest,
    upload_id: str,
    rule_id: str,
    payload: RuleIn,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> HttpResponse:
    def handle(ctx: CommandContext) -> RuleSetOut:
        upload, attempt, version, rule_set = _editable(upload_id)
        old = _find_rule(rule_set, rule_id)
        new = _make_rule(old.id, rule_set, attempt, payload)
        rules = tuple(new if r.id == old.id else r for r in rule_set.rules)
        _save(version, rule_set.model_copy(update={"rules": rules}))
        ctx.audit(
            target_type="rule", target_id=old.id, before=_rule_dump(old), after=_rule_dump(new)
        )
        return _build(upload, attempt, version)

    body = {"upload_id": upload_id, "rule_id": rule_id, **_body(payload)}
    return run_command(request, RULE_UPDATE, body, idempotency_key, handle)


@router.delete(
    "/policy-uploads/{upload_id}/rules/{rule_id}",
    response={200: RuleSetEnvelope, **_ERRORS},
    auth=_admin,
)
def delete_rule(
    request: HttpRequest,
    upload_id: str,
    rule_id: str,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> HttpResponse:
    def handle(ctx: CommandContext) -> RuleSetOut:
        upload, attempt, version, rule_set = _editable(upload_id)
        old = _find_rule(rule_set, rule_id)
        rules = tuple(r for r in rule_set.rules if r.id != old.id)
        _save(version, rule_set.model_copy(update={"rules": rules}))
        ctx.audit(target_type="rule", target_id=old.id, before=_rule_dump(old), after=None)
        return _build(upload, attempt, version)

    return run_command(
        request, RULE_DELETE, {"upload_id": upload_id, "rule_id": rule_id}, idempotency_key, handle
    )


def _find_question(rule_set: RuleSet, question_id: str) -> Question:
    found = next((q for q in rule_set.questions if q.id == question_id), None)
    if found is None:
        raise validation_error("Question does not exist")
    return found


def _question_dump(q: Question | None) -> dict[str, Any] | None:
    return None if q is None else {**q.model_dump(mode="json"), "content_hash": content_hash(q)}


def _with_questions(rule_set: RuleSet, questions: list[Question]) -> RuleSet:
    return rule_set.model_copy(update={"questions": tuple(questions)})


def _make_question(
    question_id: str,
    order: int,
    fact_id: str,
    rule_set: RuleSet,
    attempt: UploadAttempt,
    payload: QuestionEditIn,
) -> Question:
    text = logic.clean_question_text(payload.text)
    logic.check_trigger(rule_set, fact_id, payload.trigger)
    source = _source_clause(attempt, payload.clause_id)
    try:
        return Question(
            id=question_id,
            fact_id=fact_id,
            text=text,
            order=order,
            trigger=payload.trigger,
            source_clause=source,
        )
    except ValidationError as exc:
        raise validation_error(logic.first_error(exc)) from None


@router.post(
    "/policy-uploads/{upload_id}/questions", response={200: RuleSetEnvelope, **_ERRORS}, auth=_admin
)
def create_question(
    request: HttpRequest,
    upload_id: str,
    payload: QuestionIn,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> HttpResponse:
    def handle(ctx: CommandContext) -> RuleSetOut:
        upload, attempt, version, rule_set = _editable(upload_id)
        fact = next((f for f in rule_set.facts if f.id == payload.fact_id), None)
        if fact is None:
            raise validation_error("Choose a fact", "fact_id")
        if any(q.fact_id == fact.id for q in rule_set.questions):
            raise validation_error("Another question already asks this fact", "fact_id")
        order = max((q.order for q in rule_set.questions), default=0) + 1
        question = _make_question(
            f"q-{uuid.uuid4().hex[:12]}",
            order,
            fact.id,
            rule_set,
            attempt,
            QuestionEditIn(text=payload.text, trigger=payload.trigger, clause_id=payload.clause_id),
        )
        _save(version, _with_questions(rule_set, [*rule_set.questions, question]))
        ctx.audit(
            target_type="question",
            target_id=question.id,
            before=None,
            after=_question_dump(question),
        )
        return _build(upload, attempt, version)

    return run_command(
        request,
        QUESTION_CREATE,
        {"upload_id": upload_id, **_body(payload)},
        idempotency_key,
        handle,
    )


@router.put(
    "/policy-uploads/{upload_id}/questions/{question_id}",
    response={200: RuleSetEnvelope, **_ERRORS},
    auth=_admin,
)
def update_question(
    request: HttpRequest,
    upload_id: str,
    question_id: str,
    payload: QuestionEditIn,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> HttpResponse:
    def handle(ctx: CommandContext) -> RuleSetOut:
        upload, attempt, version, rule_set = _editable(upload_id)
        old = _find_question(rule_set, question_id)
        new = _make_question(old.id, old.order, old.fact_id, rule_set, attempt, payload)
        _save(
            version,
            _with_questions(rule_set, [new if q.id == old.id else q for q in rule_set.questions]),
        )
        ctx.audit(
            target_type="question",
            target_id=old.id,
            before=_question_dump(old),
            after=_question_dump(new),
        )
        return _build(upload, attempt, version)

    body = {"upload_id": upload_id, "question_id": question_id, **_body(payload)}
    return run_command(request, QUESTION_UPDATE, body, idempotency_key, handle)


@router.delete(
    "/policy-uploads/{upload_id}/questions/{question_id}",
    response={200: RuleSetEnvelope, **_ERRORS},
    auth=_admin,
)
def delete_question(
    request: HttpRequest,
    upload_id: str,
    question_id: str,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> HttpResponse:
    def handle(ctx: CommandContext) -> RuleSetOut:
        upload, attempt, version, rule_set = _editable(upload_id)
        old = _find_question(rule_set, question_id)
        count = logic.dependents(rule_set, old)
        if count:
            raise CommandError(
                ErrorCode.IN_USE,
                f"In use by {count} questions",
                InUseDetails(count=count, things="questions"),
            )
        _save(version, _with_questions(rule_set, [q for q in rule_set.questions if q.id != old.id]))
        ctx.audit(target_type="question", target_id=old.id, before=_question_dump(old), after=None)
        return _build(upload, attempt, version)

    body = {"upload_id": upload_id, "question_id": question_id}
    return run_command(request, QUESTION_DELETE, body, idempotency_key, handle)


@router.post(
    "/policy-uploads/{upload_id}/questions/{question_id}/move",
    response={200: RuleSetEnvelope, **_ERRORS},
    auth=_admin,
)
def move_question(
    request: HttpRequest,
    upload_id: str,
    question_id: str,
    payload: MoveIn,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> HttpResponse:
    def handle(ctx: CommandContext) -> RuleSetOut:
        upload, attempt, version, rule_set = _editable(upload_id)
        ordered = logic.questions_ordered(rule_set)
        index = next((i for i, q in enumerate(ordered) if q.id == question_id), None)
        if index is None:
            raise validation_error("Question does not exist")
        other = index - 1 if payload.direction == "up" else index + 1
        if not 0 <= other < len(ordered):
            raise validation_error("The question cannot move further")
        a, b = ordered[index], ordered[other]
        swapped = {
            a.id: a.model_copy(update={"order": b.order}),
            b.id: b.model_copy(update={"order": a.order}),
        }
        _save(
            version, _with_questions(rule_set, [swapped.get(q.id, q) for q in rule_set.questions])
        )
        ctx.audit(
            target_type="question",
            target_id=a.id,
            before={"order": {a.id: a.order, b.id: b.order}},
            after={"order": {a.id: b.order, b.id: a.order}},
        )
        return _build(upload, attempt, version)

    body = {"upload_id": upload_id, "question_id": question_id, **_body(payload)}
    return run_command(request, QUESTION_MOVE, body, idempotency_key, handle)
