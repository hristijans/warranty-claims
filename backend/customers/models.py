from django.db import models
from django.utils import timezone


class CustomerKind(models.TextChoices):
    PERSON = "person", "Person"
    COMPANY = "company", "Company"


class LiveCustomers(models.Manager["Customer"]):
    """The default manager: a soft-deleted customer is absent from every normal query."""

    def get_queryset(self) -> models.QuerySet["Customer"]:
        return super().get_queryset().filter(deleted_at__isnull=True)


class Customer(models.Model):
    """A person or a company. `name` is the person's name or the company name."""

    kind = models.CharField(max_length=10, choices=CustomerKind.choices)
    name = models.CharField(max_length=100)
    contact_person = models.CharField(max_length=100, blank=True, default="")  # companies only
    phone = models.CharField(max_length=40)
    email = models.CharField(max_length=254)
    address = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(default=timezone.now)
    deleted_at = models.DateTimeField(null=True, blank=True)

    objects = LiveCustomers()
    all_objects = models.Manager["Customer"]()

    class Meta:
        indexes = [models.Index(fields=["name", "id"], name="customer_name_id_idx")]

    def __str__(self) -> str:
        return f"customer {self.pk}"  # never the contact data
