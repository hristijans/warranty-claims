"""The drafting agent's commands (AD-6): it proposes, code validates, an Admin reviews.

Every route here is for the AI service's token acting on behalf of the uploading Admin. Each
`propose_*` command runs the same code as its manual twin (Stories 2.5, 2.6, 3.2, 3.3), marks
what it created as drafted by the agent, and refuses anything an Admin has reviewed. Nothing
here approves, reviews, resolves or deletes, and no route accepts clause text: the clause is
named by id and its text is always read from storage.
"""

import uuid
from typing import Annotated, Any, Literal

from django.db import transaction
from django.http import Http404, HttpRequest, HttpResponse
from ninja import Header, Router, Schema
from pydantic import Field

from accounts.models import ROLE_ADMIN, User
from commands.errors import CommandError, ErrorCode, ErrorEnvelope, validation_error
from commands.service import CommandContext, error_response, register_command, run_command
from commands.service_auth import service_token
from engine import Condition, FactType, Interval, Outcome, Question, Rule, RuleSet, content_hash

from . import drafting, editor
from . import ruleset as logic
from .clause_api import _ensure_clauses, _text
from .common import _parse_id
from .models import (
    AttemptStatus,
    Clause,
    DraftedItem,
    DraftRun,
    DraftStatus,
    GuidanceText,
    PolicyUpload,
    PolicyVersion,
    UploadAttempt,
    WorklistItem,
)
from .questions_api import _make as make_question
from .rules_api import RuleIn
from .rules_api import _make as make_rule

router = Router(tags=["internal"])

PROPOSE_FACT = register_command("draft.propose_fact")
PROPOSE_QUESTION = register_command("draft.propose_question")
PROPOSE_RULE = register_command("draft.propose_rule")
PROPOSE_GUIDANCE = register_command("draft.propose_guidance")
FLAG_AMBIGUITY = register_command("draft.flag_ambiguity")
FINISH_RUN = register_command("draft.finish")

MAX_NOTE = 300
_ERRORS: dict[int | tuple[int, ...], Any] = {
    403: ErrorEnvelope,
    409: ErrorEnvelope,
    422: ErrorEnvelope,
}
_Key = Annotated[str | None, Header(alias="Idempotency-Key")]


class Provenance(Schema):
    """Which run wrote this and with which prompt. Ids only: never prompt text."""

    run_id: str = Field(min_length=1, max_length=64)
    prompt_id: str = Field(min_length=1, max_length=100)


class FactProposal(Provenance):
    name: str
    type: FactType
    unit: str | None = None
    valid_range: Interval | None = None
    options: list[str] = []


class QuestionProposal(Provenance):
    text: str
    fact_id: str
    trigger: Condition | None = None
    clause_id: str
    item_id: str | None = None  # an item this agent drafted earlier in the run


class RuleProposal(Provenance):
    condition: Condition
    outcome: Outcome
    priority: int = Field(default=0, ge=-1_000_000, le=1_000_000)
    clause_id: str
    item_id: str | None = None


class GuidanceProposal(Provenance):
    clause_id: str


class AmbiguityFlag(Provenance):
    item_id: str
    note: str


class ProposedOut(Schema):
    status: Literal["created", "updated", "exists", "skipped"]
    kind: str
    item_id: str
    note: str = ""


class ProposedEnvelope(Schema):
    ok: Literal[True]
    result: ProposedOut


class Work:
    """A locked draft the agent may write to, with the run that authorises the write."""

    def __init__(
        self,
        ctx: CommandContext,
        upload: PolicyUpload,
        attempt: UploadAttempt,
        version: PolicyVersion,
        run: DraftRun,
        rule_set: RuleSet,
    ) -> None:
        self.ctx, self.upload, self.attempt = ctx, upload, attempt
        self.version, self.run, self.rule_set = version, run, rule_set

    def reviewed(self) -> set[str]:
        return drafting.reviewed_ids(self.version, self.rule_set)

    def drafted(self, kind: str, item_id: str) -> bool:
        found: bool = DraftedItem.objects.filter(
            version=self.version, kind=kind, item_id=item_id
        ).exists()
        return found

    def mark(self, kind: str, item_id: str, digest: str) -> None:
        DraftedItem.objects.update_or_create(
            version=self.version,
            kind=kind,
            item_id=item_id,
            defaults={"run": self.run, "drafted_hash": digest},
        )

    def save(self, rule_set: RuleSet) -> None:
        editor.save(self.version, rule_set)
        self.rule_set = rule_set

    def audit(self, kind: str, item_id: str, prov: Provenance, before: Any, after: Any) -> None:
        self.ctx.audit(
            target_type=kind,
            target_id=item_id,
            before=before,
            after={**(after or {}), "run_id": prov.run_id, "prompt_id": prov.prompt_id}
            if after is not None
            else {"run_id": prov.run_id, "prompt_id": prov.prompt_id},
        )


def _acting_admin(ctx: CommandContext) -> User:
    admin = (
        User.objects.filter(
            pk=int(ctx.principal.on_behalf_of), role=ROLE_ADMIN, is_active=True
        ).first()
        if ctx.principal.on_behalf_of and ctx.principal.on_behalf_of.isdecimal()
        else None
    )
    if admin is None:
        raise CommandError(ErrorCode.FORBIDDEN_PRINCIPAL, "Role not permitted")
    result: User = admin
    return result


def _succeeded_attempt(upload: PolicyUpload) -> UploadAttempt:
    attempt = upload.attempts.filter(status=AttemptStatus.SUCCEEDED).order_by("-number").first()
    if attempt is None or not attempt.text_file:
        raise validation_error("Upload has no source text")
    result: UploadAttempt = attempt
    return result


def open_work(ctx: CommandContext, upload_id: str, run_id: str) -> Work:
    """Lock the draft for a write. The agent needs a run that is still open, an Admin to act for,
    and a version that is still editable: an approved or archived one is never touched."""
    _acting_admin(ctx)
    upload = PolicyUpload.all_objects.filter(
        pk=_parse_id(upload_id, "Upload"), deleted_at__isnull=True
    ).first()
    if upload is None:
        raise validation_error("Upload does not exist")
    version = PolicyVersion.all_objects.select_for_update().filter(upload=upload).first()
    if version is None:
        raise validation_error("Upload has no policy version")
    if version.status not in editor.EDITABLE:
        raise validation_error("Only a draft can be changed by the drafting agent")
    run = DraftRun.objects.filter(version=version, run_id=run_id).first()
    if run is None or run.status != DraftStatus.RUNNING:
        raise validation_error("No drafting run is open for this policy")
    attempt = _succeeded_attempt(upload)
    _ensure_clauses(attempt, _text(attempt))
    return Work(ctx, upload, attempt, version, run, logic.load(version.rule_set))


def _body(request: HttpRequest, upload_id: str, payload: Schema) -> dict[str, Any]:
    return {
        "upload_id": upload_id,
        "on_behalf_of": request.auth.on_behalf_of,
        **payload.model_dump(mode="json"),
    }


def _rule_in(p: RuleProposal) -> RuleIn:
    return RuleIn(
        condition=p.condition, outcome=p.outcome, priority=p.priority, clause_id=p.clause_id
    )


def _dump(item: Rule | Question | None) -> dict[str, Any] | None:
    if item is None:
        return None
    return {**item.model_dump(mode="json"), "content_hash": content_hash(item)}


@router.post(
    "/internal/policy-drafts/{upload_id}/facts",
    response={200: ProposedEnvelope, **_ERRORS},
    auth=service_token,
    include_in_schema=False,
)
def propose_fact(
    request: HttpRequest, upload_id: str, payload: FactProposal, idempotency_key: _Key = None
) -> HttpResponse:
    def handle(ctx: CommandContext) -> ProposedOut:
        work = open_work(ctx, upload_id, payload.run_id)
        fact = logic.build_fact(
            f"f-{uuid.uuid4().hex[:12]}",
            payload.name,
            payload.type,
            payload.unit,
            payload.valid_range,
            payload.options,
        )
        same = next(
            (
                f
                for f in work.rule_set.facts
                if logic.fact_name_key(f.name) == logic.fact_name_key(fact.name)
            ),
            None,
        )
        if same is not None:  # a re-run reuses the fact a kept item already points at
            return ProposedOut(status="exists", kind="fact", item_id=same.id)
        work.save(work.rule_set.model_copy(update={"facts": (*work.rule_set.facts, fact)}))
        work.mark("fact", fact.id, content_hash(fact))
        work.audit("fact", fact.id, payload, None, {"content_hash": content_hash(fact)})
        return ProposedOut(status="created", kind="fact", item_id=fact.id)

    return run_command(
        request,
        PROPOSE_FACT,
        _body(request, upload_id, payload),
        idempotency_key,
        handle,
        csrf=False,
    )


def _flag(work: Work, item_id: str, kind: str, note: str) -> None:
    exists = WorklistItem.objects.filter(
        version=work.version, item_id=item_id, note=note, resolved=False
    ).exists()
    if not exists:
        WorklistItem.objects.create(
            version=work.version,
            item_id=item_id,
            kind=kind,
            note=note,
            created_by=drafting.SERVICE_ACTOR,
        )


@router.post(
    "/internal/policy-drafts/{upload_id}/questions",
    response={200: ProposedEnvelope, **_ERRORS},
    auth=service_token,
    include_in_schema=False,
)
def propose_question(
    request: HttpRequest, upload_id: str, payload: QuestionProposal, idempotency_key: _Key = None
) -> HttpResponse:
    def handle(ctx: CommandContext) -> ProposedOut:
        work = open_work(ctx, upload_id, payload.run_id)
        rule_set, reviewed = work.rule_set, work.reviewed()
        fact = next((f for f in rule_set.facts if f.id == payload.fact_id), None)
        if fact is None:
            raise validation_error("Choose a fact", "fact_id")
        if payload.item_id:
            old = next((q for q in rule_set.questions if q.id == payload.item_id), None)
            if old is None:
                raise validation_error("Question does not exist")
            if old.id in reviewed or not work.drafted("question", old.id):
                raise validation_error("This question was reviewed or written by hand")
            new = make_question(
                old.id, old.order, old.fact_id, rule_set, work.attempt,
                payload.text, payload.trigger, payload.clause_id,
            )  # fmt: skip
            work.save(
                rule_set.model_copy(
                    update={
                        "questions": tuple(new if q.id == old.id else q for q in rule_set.questions)
                    }
                )
            )
            work.mark("question", new.id, content_hash(new))
            work.audit("question", new.id, payload, _dump(old), _dump(new))
            return ProposedOut(status="updated", kind="question", item_id=new.id)
        same = next((q for q in rule_set.questions if q.fact_id == fact.id), None)
        if same is not None:
            if same.id in reviewed:
                _flag(work, same.id, "question", drafting.DUPLICATE_NOTE)
                return ProposedOut(
                    status="skipped", kind="question", item_id=same.id, note=drafting.DUPLICATE_NOTE
                )
            return ProposedOut(status="exists", kind="question", item_id=same.id)
        order = max((q.order for q in rule_set.questions), default=0) + 1
        question = make_question(
            f"q-{uuid.uuid4().hex[:12]}", order, fact.id, rule_set, work.attempt,
            payload.text, payload.trigger, payload.clause_id,
        )  # fmt: skip
        work.save(rule_set.model_copy(update={"questions": (*rule_set.questions, question)}))
        work.mark("question", question.id, content_hash(question))
        work.audit("question", question.id, payload, None, _dump(question))
        return ProposedOut(status="created", kind="question", item_id=question.id)

    return run_command(
        request,
        PROPOSE_QUESTION,
        _body(request, upload_id, payload),
        idempotency_key,
        handle,
        csrf=False,
    )


@router.post(
    "/internal/policy-drafts/{upload_id}/rules",
    response={200: ProposedEnvelope, **_ERRORS},
    auth=service_token,
    include_in_schema=False,
)
def propose_rule(
    request: HttpRequest, upload_id: str, payload: RuleProposal, idempotency_key: _Key = None
) -> HttpResponse:
    def handle(ctx: CommandContext) -> ProposedOut:
        work = open_work(ctx, upload_id, payload.run_id)
        rule_set, reviewed = work.rule_set, work.reviewed()
        if payload.item_id:
            old = next((r for r in rule_set.rules if r.id == payload.item_id), None)
            if old is None:
                raise validation_error("Rule does not exist")
            if old.id in reviewed or not work.drafted("rule", old.id):
                raise validation_error("This rule was reviewed or written by hand")
            new = make_rule(old.id, rule_set, work.attempt, _rule_in(payload))
            work.save(
                rule_set.model_copy(
                    update={"rules": tuple(new if r.id == old.id else r for r in rule_set.rules)}
                )
            )
            work.mark("rule", new.id, content_hash(new))
            work.audit("rule", new.id, payload, _dump(old), _dump(new))
            return ProposedOut(status="updated", kind="rule", item_id=new.id)
        for other in rule_set.rules:
            if other.condition == payload.condition and other.outcome == payload.outcome:
                if other.id in reviewed:
                    _flag(work, other.id, "rule", drafting.DUPLICATE_NOTE)
                    return ProposedOut(
                        status="skipped",
                        kind="rule",
                        item_id=other.id,
                        note=drafting.DUPLICATE_NOTE,
                    )
                return ProposedOut(status="exists", kind="rule", item_id=other.id)
        rule = make_rule(f"r-{uuid.uuid4().hex[:12]}", rule_set, work.attempt, _rule_in(payload))
        work.save(rule_set.model_copy(update={"rules": (*rule_set.rules, rule)}))
        work.mark("rule", rule.id, content_hash(rule))
        work.audit("rule", rule.id, payload, None, _dump(rule))
        return ProposedOut(status="created", kind="rule", item_id=rule.id)

    return run_command(
        request,
        PROPOSE_RULE,
        _body(request, upload_id, payload),
        idempotency_key,
        handle,
        csrf=False,
    )


@router.post(
    "/internal/policy-drafts/{upload_id}/guidance",
    response={200: ProposedEnvelope, **_ERRORS},
    auth=service_token,
    include_in_schema=False,
)
def propose_guidance(
    request: HttpRequest, upload_id: str, payload: GuidanceProposal, idempotency_key: _Key = None
) -> HttpResponse:
    def handle(ctx: CommandContext) -> ProposedOut:
        work = open_work(ctx, upload_id, payload.run_id)
        clause = Clause.objects.filter(
            attempt=work.attempt, pk=_parse_id(payload.clause_id, "Clause")
        ).first()
        if clause is None:
            raise validation_error("Choose a source clause", "clause_id")
        found = GuidanceText.objects.filter(
            version=work.version, char_start=clause.char_start, char_end=clause.char_end
        ).first()
        if found is not None:
            return ProposedOut(status="exists", kind="guidance", item_id=str(found.pk))
        item = GuidanceText.objects.create(
            version=work.version,
            document_id=str(work.upload.pk),
            char_start=clause.char_start,
            char_end=clause.char_end,
            created_by=drafting.SERVICE_ACTOR,
        )
        work.mark("guidance", str(item.pk), "")
        work.audit(
            "guidance", str(item.pk), payload, None,
            {"char_start": item.char_start, "char_end": item.char_end},
        )  # fmt: skip
        return ProposedOut(status="created", kind="guidance", item_id=str(item.pk))

    return run_command(
        request,
        PROPOSE_GUIDANCE,
        _body(request, upload_id, payload),
        idempotency_key,
        handle,
        csrf=False,
    )


@router.post(
    "/internal/policy-drafts/{upload_id}/ambiguities",
    response={200: ProposedEnvelope, **_ERRORS},
    auth=service_token,
    include_in_schema=False,
)
def flag_ambiguity(
    request: HttpRequest, upload_id: str, payload: AmbiguityFlag, idempotency_key: _Key = None
) -> HttpResponse:
    """Puts a note on the worklist. It never resolves or removes one."""

    def handle(ctx: CommandContext) -> ProposedOut:
        work = open_work(ctx, upload_id, payload.run_id)
        note = payload.note.strip()
        if not note or "\x00" in note or len(note) > MAX_NOTE:
            raise validation_error(f"Use a note of 1 to {MAX_NOTE} characters", "note")
        kind = (
            "rule"
            if any(r.id == payload.item_id for r in work.rule_set.rules)
            else "question"
            if any(q.id == payload.item_id for q in work.rule_set.questions)
            else None
        )
        if kind is None:
            raise validation_error("Flag a rule or a question that exists", "item_id")
        _flag(work, payload.item_id, kind, note)
        work.audit("worklist", payload.item_id, payload, None, {"kind": kind, "has_note": True})
        return ProposedOut(status="created", kind="flag", item_id=payload.item_id)

    return run_command(
        request,
        FLAG_AMBIGUITY,
        _body(request, upload_id, payload),
        idempotency_key,
        handle,
        csrf=False,
    )


# --- read-only query ---------------------------------------------------------------------------


class ClauseText(Schema):
    id: str
    label: str
    text: str


class ItemRef(Schema):
    id: str
    summary: str


class DraftContextOut(Schema):
    run_id: str
    clauses: list[ClauseText]
    facts: list[ItemRef]
    rules: list[ItemRef]
    questions: list[ItemRef]
    rule_set: dict[str, Any]


class DraftContextEnvelope(Schema):
    ok: Literal[True]
    result: DraftContextOut


@router.get(
    "/internal/policy-drafts/{upload_id}/context",
    response={200: DraftContextEnvelope, 403: ErrorEnvelope, 422: ErrorEnvelope},
    auth=service_token,
    include_in_schema=False,
)
def read_context(request: HttpRequest, upload_id: str, run_id: str) -> Any:
    """Clauses (text read from storage) and what the draft holds now. Read-only."""
    try:
        with transaction.atomic():
            admin_id = request.auth.on_behalf_of
            if (
                not admin_id
                or not User.objects.filter(
                    pk=int(admin_id) if admin_id.isdecimal() else -1,
                    role=ROLE_ADMIN,
                    is_active=True,
                ).exists()
            ):
                raise CommandError(ErrorCode.FORBIDDEN_PRINCIPAL, "Role not permitted")
            upload = PolicyUpload.all_objects.filter(
                pk=_parse_id(upload_id, "Upload"), deleted_at__isnull=True
            ).first()
            version = PolicyVersion.all_objects.filter(upload=upload).first() if upload else None
            run = (
                DraftRun.objects.filter(version=version, run_id=run_id).first() if version else None
            )
            if upload is None or version is None or run is None:
                raise Http404
            attempt = _succeeded_attempt(upload)
            text = _text(attempt)
            _ensure_clauses(attempt, text)
            clauses = [
                ClauseText(id=str(c.pk), label=f"C{c.label}", text=text[c.char_start : c.char_end])
                for c in Clause.objects.filter(attempt=attempt).order_by("char_start")
            ]
            rule_set = logic.load(version.rule_set)
            out = DraftContextOut(
                run_id=run.run_id,
                clauses=clauses,
                facts=[ItemRef(id=f.id, summary=f.name) for f in rule_set.facts],
                rules=[
                    ItemRef(id=r.id, summary=logic.summarize(rule_set, r.condition))
                    for r in rule_set.rules
                ],
                questions=[ItemRef(id=q.id, summary=q.text) for q in rule_set.questions],
                rule_set=logic.dump(rule_set),
            )
        return {"ok": True, "result": out}
    except CommandError as exc:
        return error_response(exc)


# --- closing a run -----------------------------------------------------------------------------


class FinishIn(Schema):
    outcome: Literal["success", "failed"]
    reason: Literal["error", "model", "budget", "timeout", "invalid"] | None = None
    mode: Literal["full", "rag"] | None = None
    embedding_model: str = Field(default="", max_length=100)
    prompt_id: str = Field(default="", max_length=100)


class FinishOut(Schema):
    status: str
    upload_status: str


class FinishEnvelope(Schema):
    ok: Literal[True]
    result: FinishOut


@router.post(
    "/internal/policy-drafts/{upload_id}/runs/{run_id}/finish",
    response={200: FinishEnvelope, **_ERRORS},
    auth=service_token,
    include_in_schema=False,
)
def finish_run(
    request: HttpRequest,
    upload_id: str,
    run_id: str,
    payload: FinishIn,
    idempotency_key: _Key = None,
) -> HttpResponse:
    """The only way a run ends. The Policy reaches Ready for review whether drafting worked or
    not; the agent has no say in a status beyond reporting that it is done."""

    def handle(ctx: CommandContext) -> FinishOut:
        _acting_admin(ctx)
        upload = PolicyUpload.all_objects.filter(
            pk=_parse_id(upload_id, "Upload"), deleted_at__isnull=True
        ).first()
        version = PolicyVersion.all_objects.select_for_update().filter(upload=upload).first()
        run = (
            DraftRun.objects.select_for_update()
            .select_related("version")
            .filter(version=version, run_id=run_id)
            .first()
            if version
            else None
        )
        if run is None or upload is None:
            raise validation_error("No drafting run is open for this policy")
        if run.status == DraftStatus.RUNNING:
            if payload.prompt_id:
                run.prompt_id = payload.prompt_id
            before = {"status": run.status}
            drafting.close_run(
                run,
                failed=(payload.reason or "error") if payload.outcome == "failed" else None,
                mode=payload.mode or "",
                embedding_model=payload.embedding_model,
            )
            ctx.audit(
                target_type="draft_run",
                target_id=run.run_id,
                before=before,
                after={
                    "status": run.status,
                    "mode": run.mode,
                    "embedding_model": run.embedding_model,
                    "prompt_id": run.prompt_id,
                    "counts": run.counts,
                    "reason": run.failure_reason,
                },
            )
        upload.refresh_from_db()
        return FinishOut(status=run.status, upload_status=upload.status)

    body = {"upload_id": upload_id, "run_id": run_id, **payload.model_dump(mode="json")}
    body["on_behalf_of"] = request.auth.on_behalf_of
    return run_command(request, FINISH_RUN, body, idempotency_key, handle, csrf=False)
