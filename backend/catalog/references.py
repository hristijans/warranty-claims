from commands.references import ReferenceCheck, ReferenceRegistry

from .models import BatteryType

# Things that reference a brand register a check here.
brand_references = ReferenceRegistry()
# Things that reference a battery type (policy versions, claims) register a check here.
battery_type_references = ReferenceRegistry()


def _live_battery_types(brand_id: int) -> int:
    count: int = BatteryType.objects.filter(brand_id=brand_id, deleted_at__isnull=True).count()
    return count


brand_references.register(ReferenceCheck("battery types", _live_battery_types))
