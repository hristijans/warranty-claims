"""Close drafting runs that never reported back, so a Policy is never stuck Ingesting.

A worker that died mid-run leaves its run open. Closing it as failed lets the Policy reach Ready
for review with whatever was written, exactly like any other failed run. Run it on a schedule.
"""

from datetime import timedelta
from typing import Any

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from policies import drafting
from policies.models import DraftRun, DraftStatus


class Command(BaseCommand):
    help = "Close drafting runs that have been open longer than --minutes as failed."

    def add_arguments(self, parser: Any) -> None:
        parser.add_argument("--minutes", type=int, default=30)

    def handle(self, *args: Any, **options: Any) -> None:
        cutoff = timezone.now() - timedelta(minutes=options["minutes"])
        closed = 0
        for pk in DraftRun.objects.filter(
            status=DraftStatus.RUNNING, started_at__lt=cutoff
        ).values_list("pk", flat=True):
            with transaction.atomic():
                run = (
                    DraftRun.objects.select_for_update()
                    .select_related("version")
                    .filter(pk=pk, status=DraftStatus.RUNNING)
                    .first()
                )
                if run is not None:
                    drafting.close_run(run, failed="timeout")
                    closed += 1
        self.stdout.write(f"Closed {closed} stale drafting run(s).")
