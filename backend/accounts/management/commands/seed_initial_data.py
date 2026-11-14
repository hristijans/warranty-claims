import os
from typing import Any

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from accounts.models import ROLE_ADMIN, ROLE_BUILDER, ROLE_TECHNICIAN, User
from catalog.models import Category

# (env prefix, role, required)
_ACCOUNTS: list[tuple[str, str, bool]] = [
    ("SEED_ADMIN", ROLE_ADMIN, True),
    ("SEED_TECHNICIAN", ROLE_TECHNICIAN, True),
    ("SEED_BUILDER", ROLE_BUILDER, False),
]


class Command(BaseCommand):
    help = "Create the initial accounts and the Battery category (idempotent)."

    def handle(self, *args: Any, **options: Any) -> None:
        plan: list[tuple[str, str, str]] = []
        for prefix, role, required in _ACCOUNTS:
            username = os.environ.get(f"{prefix}_USERNAME", "")
            password = os.environ.get(f"{prefix}_PASSWORD", "")
            if not required and not username and not password:
                continue
            for name, value in ((f"{prefix}_USERNAME", username), (f"{prefix}_PASSWORD", password)):
                if not value:
                    raise CommandError(f"Required environment variable {name} is not set")
            plan.append((username, password, role))

        usernames = [username for username, _, _ in plan]
        if len(set(usernames)) != len(usernames):
            raise CommandError("SEED_*_USERNAME values must be distinct")

        with transaction.atomic():
            for username, password, role in plan:
                user, created = User.objects.get_or_create(
                    username=username, defaults={"role": role}
                )
                if created:
                    user.set_password(password)
                    user.save(update_fields=["password"])
                if created:
                    self.stdout.write(f"created: {username} ({role})")
                    continue
                self.stdout.write(f"exists: {username} ({user.role})")
                if user.role != role:
                    self.stderr.write(
                        f"warning: {username} has stored role {user.role}, configured {role}; "
                        "left unchanged"
                    )
                if not user.is_active:
                    self.stderr.write(f"warning: {username} is inactive; left unchanged")
            Category.objects.get_or_create(name="Battery")
