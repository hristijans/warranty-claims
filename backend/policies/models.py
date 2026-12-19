from django.conf import settings
from django.db import models
from django.utils import timezone

from catalog.models import BatteryType, Brand, Category


class UploadStatus(models.TextChoices):
    INGESTING = "ingesting", "Ingesting"
    READY_FOR_REVIEW = "ready_for_review", "Ready for review"
    INGESTION_FAILED = "ingestion_failed", "Ingestion failed"


class FailureReason(models.TextChoices):
    UNREADABLE = "unreadable", "The file could not be read."
    EMPTY = "empty", "No text found. Scanned PDFs are not supported."
    ERROR = "error", "Extraction did not finish. Try again."


class AttemptStatus(models.TextChoices):
    INGESTING = "ingesting", "Ingesting"
    SUCCEEDED = "succeeded", "Succeeded"
    FAILED = "failed", "Failed"


class ProductUploads(models.Manager["PolicyUpload"]):
    """The default manager: uploads made for evaluation runs are never product data."""

    def get_queryset(self) -> models.QuerySet["PolicyUpload"]:
        return super().get_queryset().filter(eval_run_id="")


class ProductVersions(models.Manager["PolicyVersion"]):
    def get_queryset(self) -> models.QuerySet["PolicyVersion"]:
        return super().get_queryset().filter(upload__eval_run_id="")


class PolicyUpload(models.Model):
    """An uploaded policy document with its brand and battery types."""

    brand = models.ForeignKey(Brand, on_delete=models.PROTECT, related_name="policy_uploads")
    battery_types = models.ManyToManyField(BatteryType, related_name="policy_uploads")
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="policy_uploads"
    )
    status = models.CharField(
        max_length=20, choices=UploadStatus.choices, default=UploadStatus.INGESTING
    )
    created_at = models.DateTimeField(default=timezone.now)
    deleted_at = models.DateTimeField(null=True, blank=True)
    # Set only by the Builder's pipeline evaluation (Epic 10). Such an upload and its draft are
    # invisible to every product query: `objects` skips them, `all_objects` does not.
    eval_run_id = models.CharField(max_length=32, blank=True, default="")

    objects = ProductUploads()
    all_objects = models.Manager["PolicyUpload"]()

    def __str__(self) -> str:
        return f"{type(self).__name__} {self.pk}"


class UploadAttempt(models.Model):
    upload = models.ForeignKey(PolicyUpload, on_delete=models.PROTECT, related_name="attempts")
    number = models.PositiveIntegerField()
    file = models.FileField(upload_to="policy-uploads/")
    file_name = models.CharField(max_length=255)
    size = models.PositiveBigIntegerField()
    content_hash = models.CharField(max_length=64)
    status = models.CharField(
        max_length=20, choices=AttemptStatus.choices, default=AttemptStatus.INGESTING
    )
    failure_reason = models.CharField(max_length=20, choices=FailureReason.choices, blank=True)
    text_file = models.FileField(upload_to="policy-text/", null=True, blank=True)
    page_offsets = models.JSONField(default=list)
    next_clause_label = models.PositiveIntegerField(default=1)  # labels are never reused
    created_at = models.DateTimeField(default=timezone.now)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["upload", "number"], name="attempt_number_unique")
        ]

    def __str__(self) -> str:
        return f"UploadAttempt {self.pk}"


class Policy(models.Model):
    """A brand's policy for one category; versions hold the Rule Sets."""

    brand = models.ForeignKey(Brand, on_delete=models.PROTECT, related_name="policies")
    category = models.ForeignKey(Category, on_delete=models.PROTECT, related_name="policies")
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["brand", "category"], name="policy_brand_category")
        ]

    def __str__(self) -> str:
        return f"Policy {self.pk}"


class VersionStatus(models.TextChoices):
    DRAFT = "draft", "Draft"
    IN_REVIEW = "in_review", "In review"
    APPROVED = "approved", "Approved"
    ARCHIVED = "archived", "Archived"


class PolicyVersion(models.Model):
    policy = models.ForeignKey(Policy, on_delete=models.PROTECT, related_name="versions")
    parent_version = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.PROTECT, related_name="children"
    )
    upload = models.OneToOneField(PolicyUpload, on_delete=models.PROTECT, related_name="version")
    battery_types = models.ManyToManyField(BatteryType, related_name="policy_versions")
    status = models.CharField(
        max_length=20, choices=VersionStatus.choices, default=VersionStatus.DRAFT
    )
    rule_set = models.JSONField()
    approved_by = models.CharField(max_length=64, blank=True, default="")
    approved_at = models.DateTimeField(null=True, blank=True)
    # The approval that retired this version, so an archived version can say what replaced it.
    archived_by = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.PROTECT, related_name="replaced"
    )
    archived_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now)
    deleted_at = models.DateTimeField(null=True, blank=True)

    objects = ProductVersions()
    all_objects = models.Manager["PolicyVersion"]()

    def __str__(self) -> str:
        return f"{type(self).__name__} {self.pk}"


class PolicyCoverage(models.Model):
    """Which approved version is Active for a brand and battery-type pair. One row per pair, so
    a pair can never have two Active versions; approving repoints the row."""

    brand = models.ForeignKey(Brand, on_delete=models.PROTECT, related_name="coverage")
    battery_type = models.ForeignKey(BatteryType, on_delete=models.PROTECT, related_name="coverage")
    version = models.ForeignKey(PolicyVersion, on_delete=models.PROTECT, related_name="coverage")
    updated_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["brand", "battery_type"], name="coverage_pair_unique")
        ]

    def __str__(self) -> str:
        return f"PolicyCoverage {self.brand_id}/{self.battery_type_id}"


class Clause(models.Model):
    """A span of an attempt's stored text. Labels are allocated once and never reused."""

    attempt = models.ForeignKey(UploadAttempt, on_delete=models.PROTECT, related_name="clauses")
    label = models.PositiveIntegerField()
    char_start = models.PositiveIntegerField()
    char_end = models.PositiveIntegerField()  # exclusive
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["attempt", "label"], name="clause_label_unique")
        ]

    def __str__(self) -> str:
        return f"C{self.label}"


class ReviewMark(models.Model):
    """An Admin's "reviewed" mark on one Rule or Question, stored as the content hash it covered.

    Reviewed is never a flag: it is derived by comparing `reviewed_hash` with the item's
    current hash, so an edit can never leave a stale mark standing.
    """

    version = models.ForeignKey(PolicyVersion, on_delete=models.CASCADE, related_name="marks")
    item_id = models.CharField(max_length=64)
    kind = models.CharField(max_length=16)  # "rule" or "question"
    reviewed_hash = models.CharField(max_length=64)
    marked_by = models.CharField(max_length=64)
    marked_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["version", "item_id"], name="review_mark_unique")
        ]

    def __str__(self) -> str:
        return f"ReviewMark {self.item_id}"


class GuidanceText(models.Model):
    """A clause kept as wording for technicians. Only the source span is stored; the text is
    always read from the clause, and it is never part of the Rule Set the engine sees."""

    version = models.ForeignKey(PolicyVersion, on_delete=models.CASCADE, related_name="guidance")
    document_id = models.CharField(max_length=64)
    char_start = models.PositiveIntegerField()
    char_end = models.PositiveIntegerField()
    created_by = models.CharField(max_length=64)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["version", "char_start", "char_end"], name="guidance_text_unique"
            )
        ]

    def __str__(self) -> str:
        return f"GuidanceText {self.char_start}-{self.char_end}"


class WorklistItem(models.Model):
    """An Admin's doubt about one Rule or Question. A sibling of the Rule Set: the engine never
    sees it. Editing the item leaves it standing; only an explicit resolve clears it."""

    version = models.ForeignKey(PolicyVersion, on_delete=models.CASCADE, related_name="worklist")
    item_id = models.CharField(max_length=64)
    kind = models.CharField(max_length=16)  # "rule" or "question"
    note = models.CharField(max_length=300)
    created_by = models.CharField(max_length=64)
    created_at = models.DateTimeField(default=timezone.now)
    resolved = models.BooleanField(default=False)
    resolved_by = models.CharField(max_length=64, blank=True, default="")
    resolved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["id"]
        indexes = [models.Index(fields=["version", "item_id"], name="worklist_version_item_idx")]

    def __str__(self) -> str:
        return f"WorklistItem {self.item_id}"


class FindingAck(models.Model):
    """A range finding the Admin accepts, keyed by its deterministic finding id. A finding the
    engine no longer reports leaves its acknowledgement harmless."""

    version = models.ForeignKey(PolicyVersion, on_delete=models.CASCADE, related_name="acks")
    finding_id = models.CharField(max_length=128)
    acknowledged_by = models.CharField(max_length=64)
    acknowledged_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["version", "finding_id"], name="finding_ack_unique")
        ]

    def __str__(self) -> str:
        return f"FindingAck {self.finding_id}"


class DraftStatus(models.TextChoices):
    RUNNING = "running", "Running"
    SUCCEEDED = "succeeded", "Succeeded"
    FAILED = "failed", "Failed"


class DraftRun(models.Model):
    """One run of the drafting agent on a Policy Version. The mode and models are recorded so a
    draft can be compared with another; a run never changes a Policy status by itself."""

    version = models.ForeignKey(PolicyVersion, on_delete=models.CASCADE, related_name="draft_runs")
    run_id = models.CharField(max_length=64)
    number = models.PositiveIntegerField()
    status = models.CharField(
        max_length=12, choices=DraftStatus.choices, default=DraftStatus.RUNNING
    )
    mode = models.CharField(max_length=8, blank=True, default="")  # "full" or "rag"
    embedding_model = models.CharField(max_length=100, blank=True, default="")
    prompt_id = models.CharField(max_length=100, blank=True, default="")
    failure_reason = models.CharField(max_length=40, blank=True, default="")
    started_by = models.CharField(max_length=64)
    started_at = models.DateTimeField(default=timezone.now)
    finished_at = models.DateTimeField(null=True, blank=True)
    counts = models.JSONField(default=dict)

    class Meta:
        ordering = ["-number"]
        constraints = [
            models.UniqueConstraint(fields=["version", "run_id"], name="draft_run_id_unique"),
            models.UniqueConstraint(fields=["version", "number"], name="draft_run_number_unique"),
        ]

    def __str__(self) -> str:
        return f"DraftRun {self.run_id}"


class DraftedItem(models.Model):
    """Marks an item the agent wrote. The drafted hash lets the review show "edited" once an
    Admin changes it. Hand-written items have no row here, so a re-run can never touch them."""

    version = models.ForeignKey(PolicyVersion, on_delete=models.CASCADE, related_name="drafted")
    run = models.ForeignKey(DraftRun, on_delete=models.CASCADE, related_name="items")
    kind = models.CharField(max_length=16)  # fact, question, rule or guidance
    item_id = models.CharField(max_length=64)
    drafted_hash = models.CharField(max_length=64, blank=True, default="")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["version", "kind", "item_id"], name="drafted_unique")
        ]

    def __str__(self) -> str:
        return f"DraftedItem {self.kind} {self.item_id}"
