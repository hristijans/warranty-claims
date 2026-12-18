from django.conf import settings
from django.db import models
from django.db.models.functions import Lower
from django.utils import timezone

from catalog.models import BatteryType, Brand
from customers.models import Customer
from policies.models import PolicyVersion


class ClaimStatus(models.TextChoices):
    OPENED = "opened", "In progress"
    GATHERING_EVIDENCE = "gathering_evidence", "In progress"
    AWAITING_ADMIN_DECISION = "awaiting_admin_decision", "In progress"
    DECIDED = "decided", "Completed"


class LiveClaims(models.Manager["Claim"]):
    """The default manager: a soft-deleted claim does not exist for any normal query."""

    def get_queryset(self) -> models.QuerySet["Claim"]:
        return super().get_queryset().filter(deleted_at__isnull=True)


class Claim(models.Model):
    """One claim on one battery. The Policy Version and as-of date are fixed at admission."""

    # CL-000001: set right after insert in the same transaction, from the row id.
    claim_id = models.CharField(max_length=20, blank=True, default="")
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="claims"
    )
    customer = models.ForeignKey(Customer, on_delete=models.PROTECT, related_name="claims")
    brand = models.ForeignKey(Brand, on_delete=models.PROTECT, related_name="claims")
    battery_type = models.ForeignKey(BatteryType, on_delete=models.PROTECT, related_name="claims")
    serial_number = models.CharField(max_length=100)
    purchase_date = models.DateField()
    as_of_date = models.DateField()
    policy_version = models.ForeignKey(
        PolicyVersion, on_delete=models.PROTECT, related_name="claims"
    )
    status = models.CharField(
        max_length=30, choices=ClaimStatus.choices, default=ClaimStatus.OPENED
    )
    deleted_at = models.DateTimeField(null=True, blank=True)  # soft delete (Story 4.4)
    escalated_at = models.DateTimeField(null=True, blank=True)  # when it began awaiting an Admin
    created_at = models.DateTimeField(default=timezone.now)

    objects = LiveClaims()
    all_objects = models.Manager["Claim"]()

    class Meta:
        indexes = [
            models.Index(Lower("serial_number"), "brand", name="claim_serial_ci_brand_idx"),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["claim_id"], condition=~models.Q(claim_id=""), name="claim_id_unique"
            )
        ]

    def __str__(self) -> str:
        return str(self.claim_id)


class ClaimPhoto(models.Model):
    """One image of the battery. Uploaded first, then attached to a claim; never served by path."""

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    claim = models.ForeignKey(Claim, null=True, on_delete=models.CASCADE, related_name="photos")
    # Set when the image answers a file question instead of being the claim's photo.
    inspection = models.ForeignKey(
        "Inspection", null=True, blank=True, on_delete=models.SET_NULL, related_name="files"
    )
    file = models.FileField(upload_to="claim-photos/")  # server-generated name
    display_name = models.CharField(max_length=100)  # display text only, never a path
    content_type = models.CharField(max_length=20)
    size = models.PositiveIntegerField()
    created_at = models.DateTimeField(default=timezone.now)
    detached_at = models.DateTimeField(null=True, blank=True)  # replaced or removed

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["claim"],
                condition=models.Q(claim__isnull=False, detached_at__isnull=True),
                name="claim_one_live_photo",
            )
        ]

    def __str__(self) -> str:
        return f"photo {self.pk}"


class InspectionMode(models.TextChoices):
    FORM = "form", "Questions"
    CHAT = "chat", "Chat"


class Inspection(models.Model):
    """One attempt at answering the policy's questions. The mode is fixed when it starts."""

    claim = models.ForeignKey(Claim, on_delete=models.CASCADE, related_name="inspections")
    number = models.PositiveIntegerField()  # "Attempt 1": per claim, never reused
    mode = models.CharField(max_length=10, choices=InspectionMode.choices)
    answer_seq = models.PositiveIntegerField(default=0)
    deleted_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["number"]
        constraints = [
            models.UniqueConstraint(fields=["claim", "number"], name="inspection_number_unique")
        ]

    def __str__(self) -> str:
        return f"{self.claim_id} attempt {self.number}"


class ProposalSource(models.TextChoices):
    FORM = "form", "Form"
    CHAT = "chat", "Chat"


class Proposal(models.Model):
    """A candidate Answer. The form creates and confirms it in one step; chat will not."""

    inspection = models.ForeignKey(Inspection, on_delete=models.CASCADE, related_name="proposals")
    question_id = models.CharField(max_length=100)
    fact_id = models.CharField(max_length=100)
    value = models.JSONField()
    source = models.CharField(max_length=10, choices=ProposalSource.choices)
    confirmed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now)
    # Chat only (Story 6.2): what the assistant read, the unit shown, the answer_seq it was made
    # at, its hash, and when it stopped being confirmable. Form proposals leave these empty.
    raw_value = models.JSONField(null=True, blank=True)
    unit = models.CharField(max_length=20, blank=True, default="")
    answer_seq = models.PositiveIntegerField(null=True, blank=True)
    value_hash = models.CharField(max_length=64, blank=True, default="")
    expired_at = models.DateTimeField(null=True, blank=True)

    def __str__(self) -> str:
        return f"proposal {self.pk}"


class Answer(models.Model):
    """A confirmed Answer. It is never overwritten: an edit adds a new one that supersedes it."""

    inspection = models.ForeignKey(Inspection, on_delete=models.CASCADE, related_name="answers")
    proposal = models.OneToOneField(Proposal, on_delete=models.PROTECT, related_name="answer")
    question_id = models.CharField(max_length=100)
    fact_id = models.CharField(max_length=100)
    value = models.JSONField()  # bool, or a decimal as a string
    seq = models.PositiveIntegerField()  # the inspection's answer_seq once this was saved
    superseded_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["seq"]
        constraints = [
            models.UniqueConstraint(
                fields=["inspection", "fact_id"],
                condition=models.Q(superseded_at__isnull=True),
                name="answer_one_current_per_fact",
            )
        ]

    def __str__(self) -> str:
        return f"answer {self.pk}"


class Evaluation(models.Model):
    """What the engine returned for one answer_seq. At most one is current per inspection."""

    inspection = models.ForeignKey(Inspection, on_delete=models.CASCADE, related_name="evaluations")
    claim = models.ForeignKey(Claim, on_delete=models.CASCADE, related_name="+")
    answer_seq = models.PositiveIntegerField()
    policy_version = models.ForeignKey(PolicyVersion, on_delete=models.PROTECT, related_name="+")
    engine_version = models.CharField(max_length=20)
    as_of = models.DateField()
    kind = models.CharField(max_length=20)  # next_question, recommendation or escalation
    outcome = models.CharField(max_length=20, blank=True, default="")
    clause = models.JSONField(null=True, blank=True)
    detail = models.JSONField(default=dict)  # rule ids, reason, question id
    superseded_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["inspection"],
                condition=models.Q(superseded_at__isnull=True),
                name="evaluation_one_current",
            )
        ]

    def __str__(self) -> str:
        return f"evaluation {self.pk}"


class DecidedBy(models.TextChoices):
    ENGINE_ON_SUBMIT = "engine_on_submit", "Engine on submit"
    ADMIN = "admin", "Admin"


class Decision(models.Model):
    """The one Outcome of a claim. It points at the Evaluation (Recommendation) it copies."""

    claim = models.OneToOneField(Claim, on_delete=models.PROTECT, related_name="decision")
    evaluation = models.ForeignKey(Evaluation, on_delete=models.PROTECT, related_name="decisions")
    outcome = models.CharField(max_length=20)  # replace, repair or reject
    decided_by = models.CharField(max_length=20, choices=DecidedBy.choices)
    reason = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(default=timezone.now)

    def __str__(self) -> str:
        return f"decision {self.pk}"
