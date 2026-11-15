from typing import Any, NoReturn

from django.db import models
from django.utils import timezone


class AuditQuerySet(models.QuerySet["AuditEntry"]):
    def update(self, **kwargs: Any) -> NoReturn:
        raise TypeError("audit entries are append-only")

    def delete(self) -> NoReturn:
        raise TypeError("audit entries are append-only")


class AuditEntry(models.Model):
    """Append-only. The application database role holds INSERT and SELECT only."""

    principal_kind = models.CharField(max_length=20)
    principal_id = models.CharField(max_length=64)
    on_behalf_of = models.CharField(max_length=64, blank=True, default="")
    command = models.CharField(max_length=100)
    target_type = models.CharField(max_length=50)
    target_id = models.CharField(max_length=64)
    before = models.JSONField(null=True)
    after = models.JSONField(null=True)
    created_at = models.DateTimeField(default=timezone.now)  # UTC (USE_TZ, TIME_ZONE=UTC)
    idempotency_key = models.CharField(max_length=255)

    objects = AuditQuerySet.as_manager()

    def __str__(self) -> str:
        return f"{self.command} {self.target_type}:{self.target_id}"

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            raise TypeError("audit entries are append-only")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> NoReturn:
        raise TypeError("audit entries are append-only")


class IdempotencyRecord(models.Model):
    principal_kind = models.CharField(max_length=20)
    principal_id = models.CharField(max_length=64)
    command = models.CharField(max_length=100)
    key = models.CharField(max_length=255)
    payload_hash = models.CharField(max_length=64)
    status_code = models.PositiveSmallIntegerField(null=True)
    response = models.JSONField(null=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["principal_kind", "principal_id", "command", "key"],
                name="idempotency_key_unique_per_principal_command",
            )
        ]

    def __str__(self) -> str:
        return f"{self.command} {self.key}"
