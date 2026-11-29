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
