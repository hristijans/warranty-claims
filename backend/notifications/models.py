from django.conf import settings
from django.db import models
from django.utils import timezone

CLAIM_ESCALATED = "claim_escalated"
CLAIM_DECIDED = "claim_decided"
POLICY_READY = "policy_ready"


class Kind(models.TextChoices):
    CLAIM_ESCALATED = CLAIM_ESCALATED, "Claim escalated"
    CLAIM_DECIDED = CLAIM_DECIDED, "Claim decided"
    POLICY_READY = POLICY_READY, "Policy ready"


class Notification(models.Model):
    """A notice for one user. Ids and a label only: never customer contact data."""

    recipient = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="notifications"
    )
    kind = models.CharField(max_length=20, choices=Kind.choices)
    target_id = models.CharField(max_length=30)  # a claim id, or a policy version id
    label = models.CharField(max_length=100)
    read_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-created_at", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["kind", "target_id", "recipient"], name="notification_dedupe"
            )
        ]

    def __str__(self) -> str:
        return f"notification {self.pk}"
