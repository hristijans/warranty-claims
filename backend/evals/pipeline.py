"""Pipeline-level evaluation (Story 10.3): draft in an eval-scoped copy, then score the draft.

The draft is a real upload and version, but marked with the run's id so no product query can see
it (`PolicyUpload.objects` skips it). It is never approved, announced or shown to an Admin.
"""

from typing import Any, cast

from django.db import transaction
from django.utils import timezone

from accounts.models import ROLE_ADMIN, User
from commands.errors import validation_error
from commands.principal import Principal
from engine import ENGINE_VERSION, Question, Rule, RuleSet, RuleSetInvalid, validate_rule_set
from policies import ruleset as logic
from policies.models import (
    AttemptStatus,
    Clause,
    DraftRun,
    DraftStatus,
    Policy,
    PolicyUpload,
    PolicyVersion,
    UploadAttempt,
    UploadStatus,
)

from . import classify as c
from . import service
from .models import EvalResult, EvalRun, EvalRunStatus, EvalRunType
from .runner import run_all


def _source_attempt(policy: Policy, upload_id: int | None) -> UploadAttempt:
    uploads = PolicyUpload.objects.filter(brand=policy.brand, deleted_at__isnull=True)
    if upload_id is not None:
        uploads = uploads.filter(pk=upload_id)
    for upload in uploads.order_by("-id"):
        version = PolicyVersion.objects.filter(upload=upload, policy=policy).first()
        attempt = upload.attempts.filter(status=AttemptStatus.SUCCEEDED).order_by("-number").first()
        if version is not None and attempt is not None and attempt.text_file:
            result: UploadAttempt = attempt
            return result
    raise validation_error("The policy has no stored extraction to draft from")


@transaction.atomic
def start(
    principal: Principal,
    *,
    policy_id: int,
    config: dict[str, Any],
    source_upload_id: int | None = None,
    baseline_version_id: int | None = None,
    admin_id: int | None = None,
) -> dict[str, Any]:
    service.require_builder(principal)
    policy = service._policy(policy_id)
    if not service.latest_cases(policy):
        raise validation_error("The policy has no evaluation cases")
    admin = (
        User.objects.filter(pk=admin_id, role=ROLE_ADMIN, is_active=True)
        if admin_id
        else User.objects.filter(role=ROLE_ADMIN, is_active=True).order_by("id")
    ).first()
    if admin is None:
        raise validation_error("An active Admin is needed to act for")
    source = _source_attempt(policy, source_upload_id)
    baseline = None
    if baseline_version_id is not None:
        baseline = PolicyVersion.objects.filter(pk=baseline_version_id, policy=policy).first()
    elif policy.versions.filter(status="approved").exists():
        baseline = policy.versions.filter(status="approved").order_by("-created_at").first()
    cases = service.latest_cases(policy)
    run = EvalRun.objects.create(
        run_type=EvalRunType.PIPELINE,
        policy=policy,
        engine_version=ENGINE_VERSION,
        set_version=service.set_version(cases),
        config={**config, "baseline_version_id": baseline.pk if baseline else None},
    )
    upload = PolicyUpload.all_objects.create(
        brand=policy.brand,
        uploaded_by=admin,
        status=UploadStatus.INGESTING,
        eval_run_id=str(run.pk),
    )
    upload.battery_types.set(source.upload.battery_types.all())
    attempt = UploadAttempt(
        upload=upload,
        number=1,
        file_name=source.file_name,
        size=source.size,
        content_hash=source.content_hash,
        status=AttemptStatus.SUCCEEDED,
        page_offsets=source.page_offsets,
        finished_at=timezone.now(),
    )
    attempt.file.name = source.file.name  # the same stored files; nothing is copied or exposed
    attempt.text_file.name = source.text_file.name
    attempt.save()
    version = PolicyVersion.all_objects.create(
        policy=policy, upload=upload, rule_set=RuleSet().model_dump(mode="json")
    )
    version.battery_types.set(source.upload.battery_types.all())
    draft = DraftRun.objects.create(
        version=version, run_id=f"eval-{run.pk}", number=1, started_by=str(admin.pk)
    )
    service._audit(principal, "eval.pipeline_start", str(run.pk), None, {"upload": upload.pk})
    return {
        "eval_run_id": run.pk,
        "upload_id": upload.pk,
        "run_id": draft.run_id,
        "on_behalf_of": str(admin.pk),
    }


def _linked(rule_set: RuleSet, upload: PolicyUpload, attempt: UploadAttempt) -> int:
    spans = set(Clause.objects.filter(attempt=attempt).values_list("char_start", "char_end"))
    items: list[Rule | Question] = [*rule_set.rules, *rule_set.questions]
    return sum(
        1
        for i in items
        if str(i.source_clause.document_id) == str(upload.pk)
        and (i.source_clause.char_start, i.source_clause.char_end) in spans
    )


def _fail(run: EvalRun, reason: str, stats: dict[str, Any]) -> None:
    run.status = EvalRunStatus.FAILED
    run.failure_reason = reason[:300]
    run.draft_stats = stats
    run.finished_at = timezone.now()
    run.save(update_fields=["status", "failure_reason", "draft_stats", "finished_at"])


@transaction.atomic
def complete(principal: Principal, eval_run_id: int, *, failure: str = "") -> EvalRun:
    """Score the finished draft. A failed or invalid draft is stored as failed with its reason and
    no results, so nothing reads as a complete run."""
    service.require_builder(principal)
    run = EvalRun.objects.select_for_update().filter(pk=eval_run_id).first()
    if run is None or run.run_type != EvalRunType.PIPELINE:
        raise validation_error("Pipeline run does not exist")
    if run.status != EvalRunStatus.RUNNING:
        return cast(EvalRun, run)  # a replay changes nothing
    upload = PolicyUpload.all_objects.get(eval_run_id=str(run.pk))
    version = PolicyVersion.all_objects.get(upload=upload)
    draft = version.draft_runs.first()
    attempt = upload.attempts.get()
    rule_set = logic.load(version.rule_set)
    counts = draft.counts if draft else {}
    stats: dict[str, Any] = {
        "validated": False,
        "items": sum(int(counts.get(k, 0)) for k in ("facts", "questions", "rules", "guidance")),
        "flags": int(counts.get("flags", 0)),
        "linked": _linked(rule_set, upload, attempt),
    }
    if draft is not None:
        run.config = {
            **run.config,
            "mode": draft.mode,
            "embedding_model": draft.embedding_model,
            "prompt_id": draft.prompt_id or run.config.get("prompt_id"),
            "draft_run_id": draft.run_id,
        }
        run.save(update_fields=["config"])
    if failure or draft is None or draft.status != DraftStatus.SUCCEEDED:
        reason = failure or f"drafting ended as {draft.failure_reason if draft else 'missing'}"
        _fail(run, reason, stats)
        return cast(EvalRun, run)
    try:
        validate_rule_set(rule_set)
    except RuleSetInvalid as exc:
        _fail(run, f"the draft did not validate: {exc}", stats)
        return cast(EvalRun, run)
    stats["validated"] = True
    cases = service.latest_cases(run.policy)
    report = service.store_results(run, rule_set, cases)
    run.draft_stats = stats
    baseline_id = run.config.get("baseline_version_id")
    baseline = PolicyVersion.objects.filter(pk=baseline_id).first() if baseline_id else None
    if baseline is not None:
        scored = [s for _, s, _ in run_all(logic.load(baseline.rule_set), cases)]
        run.config = {**run.config, "baseline": c.build_report(scored)}
    run.save(update_fields=["draft_stats", "config"])
    service._audit(principal, "eval.pipeline_complete", str(run.pk), None, {"report": report})
    return cast(EvalRun, run)


__all__ = ["EvalResult", "complete", "start"]
