"""Re-apply the AI role's grants. Run as the schema owner after creating the role on an existing
database (a fresh database gets them from the 0002_ai_schema migration)."""

from typing import Any

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction

from commands import ai_schema


class Command(BaseCommand):
    help = "Grant the AI service role its read views and checkpoint tables."

    def handle(self, *args: Any, **options: Any) -> None:
        with transaction.atomic(), connection.cursor() as cursor:
            if not ai_schema.grant_ai_role(cursor, settings.AI_DB_ROLE):
                raise CommandError(f"role {settings.AI_DB_ROLE!r} does not exist")
        self.stdout.write(f"granted to {settings.AI_DB_ROLE}")
