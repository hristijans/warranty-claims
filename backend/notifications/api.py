"""The bell: unread count, the newest notifications, and marking one read."""

from typing import Annotated, Any, Literal

from django.http import Http404, HttpRequest, HttpResponse
from django.utils import timezone
from ninja import Header, NinjaAPI, Schema

from accounts.permissions import authenticated
from commands.errors import ErrorEnvelope
from commands.http import register_command_error_handlers
from commands.service import CommandContext, register_command, run_command

from .models import Notification

api = NinjaAPI(urls_namespace="notifications", docs_url=None, openapi_url=None)
register_command_error_handlers(api)

NOTIFICATION_READ = register_command("notification.read")
LIST_SIZE = 20


class NotificationOut(Schema):
    id: str
    kind: Literal["claim_escalated", "claim_decided", "policy_ready"]
    target_id: str
    label: str
    read: bool
    created_at: str


class NotificationList(Schema):
    items: list[NotificationOut]
    unread: int


class NotificationListEnvelope(Schema):
    ok: Literal[True]
    result: NotificationList


class UnreadOut(Schema):
    unread: int


class UnreadEnvelope(Schema):
    ok: Literal[True]
    result: UnreadOut


class NotificationEnvelope(Schema):
    ok: Literal[True]
    result: NotificationOut


def _out(n: Notification) -> NotificationOut:
    return NotificationOut(
        id=str(n.pk),
        kind=n.kind,
        target_id=n.target_id,
        label=n.label,
        read=n.read_at is not None,
        created_at=n.created_at.isoformat(),
    )


def _unread(user: Any) -> int:
    count: int = Notification.objects.filter(recipient=user, read_at__isnull=True).count()
    return count


@api.get("/notifications", response={200: NotificationListEnvelope}, auth=authenticated)
def list_notifications(request: HttpRequest) -> dict[str, Any]:
    mine = Notification.objects.filter(recipient=request.auth)
    items = [_out(n) for n in mine[:LIST_SIZE]]
    return {"ok": True, "result": {"items": items, "unread": _unread(request.auth)}}


@api.get("/notifications/unread", response={200: UnreadEnvelope}, auth=authenticated)
def unread_count(request: HttpRequest) -> dict[str, Any]:
    return {"ok": True, "result": {"unread": _unread(request.auth)}}


@api.post(
    "/notifications/{notification_id}/read",
    response={200: NotificationEnvelope, 403: ErrorEnvelope},
    auth=authenticated,
)
def mark_read(
    request: HttpRequest,
    notification_id: str,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> HttpResponse:
    def handle(ctx: CommandContext) -> NotificationOut:
        pk = int(notification_id) if notification_id.isascii() and notification_id.isdigit() else 0
        found = (
            Notification.objects.select_for_update()
            .filter(pk=pk if pk < 2**62 else 0, recipient=request.auth)
            .first()
        )
        if found is None:
            raise Http404
        if found.read_at is None:  # reading twice changes nothing
            found.read_at = timezone.now()
            found.save(update_fields=["read_at"])
            ctx.audit(
                target_type="notification",
                target_id=str(found.pk),
                before={"read": False},
                after={"read": True},
            )
        return _out(found)

    return run_command(request, NOTIFICATION_READ, {"id": notification_id}, idempotency_key, handle)
