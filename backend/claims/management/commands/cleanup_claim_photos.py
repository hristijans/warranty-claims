"""Delete photos never attached, or replaced or removed, more than 24 hours ago."""

import datetime
from typing import Any

from django.core.management.base import BaseCommand
from django.db.models import Q
from django.utils import timezone

from claims.models import ClaimPhoto

GRACE = datetime.timedelta(hours=24)


class Command(BaseCommand):
    help = "Remove orphaned and detached claim photos older than 24 hours."

    def handle(self, *args: Any, **options: Any) -> None:
        cutoff = timezone.now() - GRACE
        stale = ClaimPhoto.objects.filter(
            Q(claim__isnull=True, inspection__isnull=True, created_at__lt=cutoff)
            | Q(detached_at__lt=cutoff)
        )
        removed = 0
        for photo in stale:
            photo.file.delete(save=False)
            photo.delete()
            removed += 1
        self.stdout.write(f"removed {removed} photo(s)")
