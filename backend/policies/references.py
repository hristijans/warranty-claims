"""Register what policy uploads and versions pin, so brands and battery types cannot be deleted."""

from catalog.references import battery_type_references, brand_references
from commands.references import ReferenceCheck

from .models import PolicyUpload, PolicyVersion


def _brand_uploads(brand_id: int) -> int:
    count: int = PolicyUpload.objects.filter(brand_id=brand_id, deleted_at__isnull=True).count()
    return count


def _type_uploads(type_id: int) -> int:
    count: int = PolicyUpload.objects.filter(
        battery_types__pk=type_id, deleted_at__isnull=True
    ).count()
    return count


def _type_versions(type_id: int) -> int:
    count: int = PolicyVersion.objects.filter(
        battery_types__pk=type_id, deleted_at__isnull=True
    ).count()
    return count


def register() -> None:
    brand_references.register(ReferenceCheck("policy uploads", _brand_uploads))
    battery_type_references.register(ReferenceCheck("policy uploads", _type_uploads))
    battery_type_references.register(ReferenceCheck("policy versions", _type_versions))
