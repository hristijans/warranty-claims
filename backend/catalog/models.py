from django.db import models
from django.db.models.functions import Lower
from django.utils import timezone


class Category(models.Model):
    name = models.CharField(max_length=100, unique=True)

    def __str__(self) -> str:
        return str(self.name)


class Brand(models.Model):
    name = models.CharField(max_length=100)
    deleted_at = models.DateTimeField(null=True, blank=True)  # soft delete; the row is kept
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                Lower("name"),
                condition=models.Q(deleted_at__isnull=True),
                name="brand_name_unique_ci_when_not_deleted",
            )
        ]

    def __str__(self) -> str:
        return str(self.name)


class BatteryType(models.Model):
    name = models.CharField(max_length=100)
    brand = models.ForeignKey(Brand, on_delete=models.PROTECT, related_name="battery_types")
    category = models.ForeignKey(Category, on_delete=models.PROTECT, related_name="battery_types")
    deleted_at = models.DateTimeField(null=True, blank=True)  # soft delete; the row is kept
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                Lower("name"),
                "brand",
                "category",
                condition=models.Q(deleted_at__isnull=True),
                name="batterytype_name_unique_ci_per_brand_category_when_not_deleted",
            )
        ]

    def __str__(self) -> str:
        return str(self.name)
