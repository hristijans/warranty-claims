from typing import Any

from django.conf import settings
from django.db import migrations

from commands import ai_schema


def create(apps: Any, schema_editor: Any) -> None:
    with schema_editor.connection.cursor() as cursor:
        ai_schema.create_schemas(cursor)
        ai_schema.grant_ai_role(cursor, settings.AI_DB_ROLE)


class Migration(migrations.Migration):
    dependencies = [
        ("commands", "0001_initial"),
        ("claims", "0006_decision"),
        ("policies", "0007_archived_by"),
    ]

    operations = [migrations.RunPython(create, migrations.RunPython.noop)]
