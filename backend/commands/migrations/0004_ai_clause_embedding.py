from typing import Any

from django.conf import settings
from django.db import migrations

from commands import ai_schema


def create(apps: Any, schema_editor: Any) -> None:
    with schema_editor.connection.cursor() as cursor:
        ai_schema.create_schemas(cursor)  # idempotent: adds the retrieval index table
        ai_schema.grant_ai_role(cursor, settings.AI_DB_ROLE)


class Migration(migrations.Migration):
    dependencies = [("commands", "0003_ai_evaluation_view")]

    operations = [migrations.RunPython(create, migrations.RunPython.noop)]
