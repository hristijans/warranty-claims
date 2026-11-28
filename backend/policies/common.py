"""Schemas and helpers shared by the policy endpoints."""

from ninja import Schema

from commands.errors import validation_error

from .models import (
    FailureReason,
    PolicyUpload,
    PolicyVersion,
    UploadAttempt,
    UploadStatus,
    VersionStatus,
)


class NamedRef(Schema):
    id: str
    name: str


class AttemptOut(Schema):
    id: str
    number: int
    file_name: str
    size: int
    status: str
    failure_reason: str | None
    failure_message: str | None
    created_at: str


class UploadOut(Schema):
    id: str
    brand: NamedRef
    battery_types: list[NamedRef]
    file_name: str
    size: int
    status: str
    failure_reason: str | None
    failure_message: str | None
    openable: bool
    version_status: str | None
    created_at: str
    attempts: list[AttemptOut]


def _parse_id(raw: str, what: str) -> int:
    if not (raw.isascii() and raw.isdigit() and len(raw) <= 18):
        raise validation_error(f"{what} does not exist")
    return int(raw)


def _reason(attempt: UploadAttempt) -> tuple[str | None, str | None]:
    if not attempt.failure_reason:
        return None, None
    return attempt.failure_reason, FailureReason(attempt.failure_reason).label


def _attempt_out(attempt: UploadAttempt) -> AttemptOut:
    reason, message = _reason(attempt)
    return AttemptOut(
        id=str(attempt.pk),
        number=attempt.number,
        file_name=attempt.file_name,
        size=attempt.size,
        status=attempt.status,
        failure_reason=reason,
        failure_message=message,
        created_at=attempt.created_at.isoformat(),
    )


def _upload_out(upload: PolicyUpload) -> UploadOut:
    attempts = list(upload.attempts.order_by("-number"))
    version_status = (
        PolicyVersion.objects.filter(upload=upload).values_list("status", flat=True).first()
    )
    latest = attempts[0]
    reason, message = _reason(latest)
    return UploadOut(
        id=str(upload.pk),
        brand=NamedRef(id=str(upload.brand_id), name=upload.brand.name),
        battery_types=[
            NamedRef(id=str(t.pk), name=t.name) for t in upload.battery_types.order_by("name")
        ],
        file_name=latest.file_name,
        size=latest.size,
        status=upload.status,
        failure_reason=reason,
        failure_message=message,
        openable=upload.status == UploadStatus.READY_FOR_REVIEW
        and version_status in (VersionStatus.DRAFT, VersionStatus.IN_REVIEW),
        version_status=version_status,
        created_at=upload.created_at.isoformat(),
        attempts=[_attempt_out(a) for a in attempts],
    )
