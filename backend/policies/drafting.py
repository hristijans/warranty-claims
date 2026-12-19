"""Drafting runs: opening one, pruning a previous draft, and closing it.

Django owns every status change. The agent only proposes items through the narrow commands in
`agent_api`; opening a run and finishing it are the only places that touch a Policy's status.
"""

import logging
import uuid

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from notifications.models import POLICY_READY, Notification
from notifications.service import notify

from engine import RuleSet, content_hash

from . import enqueue
from . import ruleset as logic
from .models import (
    DraftedItem,
    DraftRun,
    DraftStatus,
    GuidanceText,
    PolicyUpload,
    PolicyVersion,
    ReviewMark,
    UploadStatus,
    WorklistItem,
)

log = logging.getLogger(__name__)

SERVICE_ACTOR = "ai_service"
KIND_FACT, KIND_QUESTION, KIND_RULE, KIND_GUIDANCE = "fact", "question", "rule", "guidance"
DRAFT_FAILED_LINE = "Drafting failed. Write the rules by hand."
DUPLICATE_NOTE = "Possible duplicate of a reviewed item"
FAILURE_REASONS = frozenset({"error", "model", "budget", "timeout", "enqueue", "invalid"})


def enabled() -> bool:
    return bool(settings.POLICY_DRAFTING_ENABLED)


def reviewed_ids(version: PolicyVersion, rule_set: RuleSet) -> set[str]:
    """Rules and Questions whose current content is the content an Admin marked reviewed."""
    marks = dict(ReviewMark.objects.filter(version=version).values_list("item_id", "reviewed_hash"))
    current = {r.id: content_hash(r) for r in rule_set.rules}
    current.update({q.id: content_hash(q) for q in rule_set.questions})
    return {i for i, h in current.items() if marks.get(i) == h}


def open_run(version: PolicyVersion, admin_id: str, upload: PolicyUpload) -> DraftRun:
    """Start a run: prune what an earlier run left unreviewed, then queue the agent."""
    last = version.draft_runs.order_by("-number").first()
    run: DraftRun = DraftRun.objects.create(
        version=version,
        run_id=uuid.uuid4().hex,
        number=(last.number if last else 0) + 1,
        started_by=admin_id,
    )
    if last is not None:
        prune(version)
    run_id, upload_id = run.run_id, upload.pk
    transaction.on_commit(lambda: _enqueue_or_fail(upload_id, run_id, admin_id))
    return run


def _enqueue_or_fail(upload_id: int, run_id: str, admin_id: str) -> None:
    try:
        enqueue.send_draft_task(upload_id, run_id, admin_id)
    except Exception:
        log.exception("could not enqueue drafting for upload %s", upload_id)
        with transaction.atomic():
            run = (
                DraftRun.objects.select_for_update()
                .select_related("version__upload")
                .filter(run_id=run_id)
                .first()
            )
            if run is not None and run.status == DraftStatus.RUNNING:
                close_run(run, failed="enqueue")


def prune(version: PolicyVersion) -> None:
    """Remove the agent's unreviewed items so a new run can replace them. Only rows in
    DraftedItem are candidates, so hand-written items are never touched, and a reviewed item is
    always kept."""
    rule_set = logic.load(version.rule_set)
    reviewed = reviewed_ids(version, rule_set)
    drafted: dict[str, set[str]] = {}
    for d in DraftedItem.objects.filter(version=version):
        drafted.setdefault(d.kind, set()).add(d.item_id)
    drop_rules = {r.id for r in rule_set.rules if r.id in drafted.get(KIND_RULE, set())} - reviewed
    drop_questions = {
        q.id for q in rule_set.questions if q.id in drafted.get(KIND_QUESTION, set())
    } - reviewed
    # A kept Question whose trigger reads a dropped Question's fact would be left dangling, so
    # that Question stays too; repeat until nothing more changes.
    changed = True
    while changed:
        changed = False
        for q in rule_set.questions:
            if q.id in drop_questions and any(
                o.id not in drop_questions and logic._uses(o.trigger, q.fact_id)
                for o in rule_set.questions
            ):
                drop_questions.discard(q.id)
                changed = True
    trimmed = rule_set.model_copy(
        update={
            "rules": tuple(r for r in rule_set.rules if r.id not in drop_rules),
            "questions": tuple(q for q in rule_set.questions if q.id not in drop_questions),
        }
    )
    drop_facts = {
        f.id
        for f in trimmed.facts
        if f.id in drafted.get(KIND_FACT, set()) and not logic.usage(trimmed, f.id).total
    }
    trimmed = trimmed.model_copy(
        update={"facts": tuple(f for f in trimmed.facts if f.id not in drop_facts)}
    )
    logic.check(trimmed)
    version.rule_set = logic.dump(trimmed)
    version.save(update_fields=["rule_set"])
    gone = drop_rules | drop_questions | drop_facts
    ReviewMark.objects.filter(version=version, item_id__in=gone).delete()
    WorklistItem.objects.filter(version=version, item_id__in=gone).delete()
    guidance = {int(i) for i in drafted.get(KIND_GUIDANCE, set())}
    GuidanceText.objects.filter(version=version, pk__in=guidance).delete()
    DraftedItem.objects.filter(version=version, kind=KIND_GUIDANCE).delete()
    DraftedItem.objects.filter(version=version, item_id__in=gone).delete()
    # Anything the agent drafted that no longer exists in the Rule Set has no row to keep.
    present = {r.id for r in trimmed.rules} | {q.id for q in trimmed.questions}
    present |= {f.id for f in trimmed.facts}
    DraftedItem.objects.filter(version=version).exclude(item_id__in=present).delete()


def close_run(
    run: DraftRun, *, failed: str | None, mode: str = "", embedding_model: str = ""
) -> None:
    """End a run. Success or failure, the Policy reaches Ready for review and the uploading
    Admin is told, so a failed run never blocks anyone."""
    version = run.version
    run.status = DraftStatus.FAILED if failed else DraftStatus.SUCCEEDED
    run.failure_reason = failed or ""
    run.finished_at = timezone.now()
    if mode:
        run.mode = mode
    if embedding_model:
        run.embedding_model = embedding_model
    items = DraftedItem.objects.filter(run=run)
    run.counts = {
        "facts": items.filter(kind=KIND_FACT).count(),
        "questions": items.filter(kind=KIND_QUESTION).count(),
        "rules": items.filter(kind=KIND_RULE).count(),
        "guidance": items.filter(kind=KIND_GUIDANCE).count(),
        "flags": WorklistItem.objects.filter(
            version=version, created_by=SERVICE_ACTOR, created_at__gte=run.started_at
        ).count(),
    }
    run.save()
    upload = PolicyUpload.all_objects.select_for_update().get(pk=version.upload_id)
    if upload.status == UploadStatus.INGESTING:
        upload.status = UploadStatus.READY_FOR_REVIEW
        upload.save(update_fields=["status"])
    if upload.eval_run_id:
        return  # an evaluation draft is never announced to anyone
    # A later run tells the Admin again: replace the old notice so it shows as new.
    Notification.objects.filter(
        kind=POLICY_READY, target_id=str(version.pk), recipient=upload.uploaded_by
    ).delete()
    notify(
        [upload.uploaded_by],
        POLICY_READY,
        str(version.pk),
        "Ingestion completed, ready for review",
    )
