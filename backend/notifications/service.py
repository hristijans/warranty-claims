"""Create notifications inside the caller's transaction. A replay never makes a second one."""

from collections.abc import Iterable

from accounts.models import User

from .models import Notification


def notify(recipients: Iterable[User], kind: str, target_id: str, label: str) -> int:
    """One notification per recipient; the dedupe key ignores a repeat. Returns rows made."""
    rows = [
        Notification(recipient=r, kind=kind, target_id=target_id, label=label[:100])
        for r in recipients
    ]
    made = Notification.objects.bulk_create(rows, ignore_conflicts=True)
    return len(made)


def active_admins() -> list[User]:
    return list(User.objects.filter(role="admin", is_active=True).order_by("pk"))
