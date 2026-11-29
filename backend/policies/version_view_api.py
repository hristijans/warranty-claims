"""The read-only view of an approved or archived version: header, history and frozen content."""

from datetime import datetime
from typing import Any, Literal

from django.http import HttpRequest
from ninja import Router, Schema

from accounts.models import User
from commands.errors import ErrorEnvelope

from . import editor
from .models import PolicyVersion, VersionStatus

router = Router()


class Replacement(Schema):
    upload_id: str
    approved_by: str | None
    approved_at: datetime | None


class HistoryItem(Schema):
    upload_id: str
    status: str
    approved_by: str | None
    approved_at: datetime | None
    created_at: datetime
    current: bool


class VersionView(Schema):
    status: str
    brand: str
    battery_types: list[str]
    approved_by: str | None
    approved_at: datetime | None
    replaced_by: Replacement | None
    archived_at: datetime | None
    history: list[HistoryItem]
    content: editor.RuleSetOut


class VersionEnvelope(Schema):
    ok: Literal[True] = True
    result: VersionView


def _who(user_id: str) -> str | None:
    if not user_id:
        return None
    user = User.objects.filter(pk=user_id).first() if user_id.isdigit() else None
    return user.username if user else user_id


@router.get(
    "/policy-uploads/{upload_id}/version-view",
    response={200: VersionEnvelope, 403: ErrorEnvelope, 422: ErrorEnvelope},
    auth=editor.admin,
)
def get_version_view(request: HttpRequest, upload_id: str) -> dict[str, Any]:
    """Read-only. Rules and Questions come from the stored Rule Set, which is frozen on approval."""
    upload, attempt, version = editor.ready_rule_set(upload_id)
    upload_row = version.upload
    versions = (
        PolicyVersion.objects.filter(policy=version.policy, deleted_at__isnull=True)
        .select_related("upload")
        .order_by("-pk")
    )
    replaced = version.archived_by
    result = VersionView(
        status=version.status,
        brand=upload_row.brand.name,
        battery_types=[t.name for t in upload_row.battery_types.order_by("name")],
        approved_by=_who(version.approved_by),
        approved_at=version.approved_at,
        replaced_by=(
            Replacement(
                upload_id=str(replaced.upload_id),
                approved_by=_who(replaced.approved_by),
                approved_at=replaced.approved_at,
            )
            if replaced is not None and version.status == VersionStatus.ARCHIVED
            else None
        ),
        archived_at=version.archived_at,
        history=[
            HistoryItem(
                upload_id=str(v.upload_id),
                status=v.status,
                approved_by=_who(v.approved_by),
                approved_at=v.approved_at,
                created_at=v.created_at,
                current=v.pk == version.pk,
            )
            for v in versions
        ],
        content=editor.build(upload, attempt, version),
    )
    return {"ok": True, "result": result}
