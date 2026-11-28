import json
import logging
import unicodedata
from typing import Annotated, Any, Literal

from django.db import transaction
from django.http import FileResponse, Http404, HttpRequest, HttpResponse
from django.utils import timezone
from ninja import File, Form, Header, NinjaAPI, Router, Schema, UploadedFile
from pydantic import Field

from accounts.models import ROLE_ADMIN
from accounts.permissions import require_role
from catalog.models import BatteryType, Brand
from commands.errors import CommandError, ErrorCode, ErrorEnvelope, validation_error
from commands.http import register_command_error_handlers
from commands.service import CommandContext, register_command, run_command
from commands.service_auth import service_token
from engine import RuleSet

from . import enqueue, storage
from .models import (
    AttemptStatus,
    FailureReason,
    Policy,
    PolicyUpload,
    PolicyVersion,
    UploadAttempt,
    UploadStatus,
)

log = logging.getLogger(__name__)

api = NinjaAPI(urls_namespace="policies", docs_url=None, openapi_url=None)
register_command_error_handlers(api)
router = Router()

UPLOAD_CREATE = register_command("policy_upload.create")
UPLOAD_REUPLOAD = register_command("policy_upload.reupload")
EXTRACTION_RESULT = register_command("policy_upload.report_extraction")
DOWNLOAD_URL = register_command("policy_upload.issue_download_url")

MIN_TEXT_CHARACTERS = 100
MAX_TEXT_CHARACTERS = 5_000_000
MAX_PAGES = 2000
_admin = require_role(ROLE_ADMIN)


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
    created_at: str
    attempts: list[AttemptOut]


class UploadEnvelope(Schema):
    ok: Literal[True]
    result: UploadOut


class UploadListEnvelope(Schema):
    ok: Literal[True]
    result: list[UploadOut]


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
        openable=upload.status == UploadStatus.READY_FOR_REVIEW,
        created_at=upload.created_at.isoformat(),
        attempts=[_attempt_out(a) for a in attempts],
    )


def _parse_id(raw: str, what: str) -> int:
    if not (raw.isascii() and raw.isdigit() and len(raw) <= 18):
        raise validation_error(f"{what} does not exist")
    return int(raw)


def _read_pdf(file: UploadedFile | None) -> tuple[bytes, str]:
    if file is None:
        raise validation_error("Choose a PDF file", "file")
    if file.size is None or file.size == 0:
        raise validation_error("The file is empty", "file")
    if file.size > storage.MAX_PDF_BYTES:
        raise validation_error("File is too large (max 10 MB).", "file")
    data = file.read()
    if not data.startswith(storage.PDF_MAGIC):
        raise validation_error("File type not accepted (PDF only).", "file")
    name = (file.name or "policy.pdf").replace("\x00", "")
    name = name.rsplit("/", 1)[-1].rsplit("\\", 1)[-1][:255] or "policy.pdf"
    return data, name


def _validated_types(brand_id: int, raw_ids: list[str]) -> tuple[Brand, list[BatteryType]]:
    if not raw_ids:
        raise validation_error("Choose at least one battery type", "battery_type_ids")
    ids = sorted({_parse_id(r, "Battery type") for r in raw_ids})
    # Shared locks keep the brand and its types from being deleted or moved mid-upload.
    brand = Brand.objects.select_for_update(no_key=True).filter(pk=brand_id).first()
    if brand is None or brand.deleted_at is not None:
        raise validation_error("Brand does not exist", "brand_id")
    types = list(
        BatteryType.objects.select_for_update(no_key=True)
        .filter(pk__in=ids)
        .select_related("category")
        .order_by("pk")
    )
    if len(types) != len(ids) or any(t.deleted_at is not None for t in types):
        raise validation_error("A battery type does not exist", "battery_type_ids")
    if any(t.brand_id != brand.pk for t in types):
        raise validation_error("Battery types must belong to the chosen brand", "battery_type_ids")
    if len({t.category_id for t in types}) != 1:
        raise validation_error("Battery types must share one category", "battery_type_ids")
    return brand, types


def _store_attempt(upload: PolicyUpload, number: int, data: bytes, name: str) -> UploadAttempt:
    attempt = UploadAttempt(
        upload=upload,
        number=number,
        file_name=name,
        size=len(data),
        content_hash=storage.sha256(data),
    )
    attempt.file.save(f"{storage.sha256(data)[:16]}-{number}.pdf", storage.content_file(data, name))
    attempt.save()
    transaction.on_commit(lambda: _enqueue_or_fail(upload.pk, attempt.pk))
    return attempt


def _enqueue_or_fail(upload_id: int, attempt_id: int) -> None:
    """Publish after commit; if the broker is down, fail the attempt so it can be re-uploaded."""
    try:
        enqueue.send_extract_task(upload_id, attempt_id)
    except Exception:
        log.exception("could not enqueue extraction for attempt %s", attempt_id)
        with transaction.atomic():
            attempt = UploadAttempt.objects.select_for_update().get(pk=attempt_id)
            if attempt.status != AttemptStatus.INGESTING:
                return
            attempt.status = AttemptStatus.FAILED
            attempt.failure_reason = FailureReason.ERROR
            attempt.finished_at = timezone.now()
            attempt.save(update_fields=["status", "failure_reason", "finished_at"])
            PolicyUpload.objects.filter(pk=upload_id).update(status=UploadStatus.INGESTION_FAILED)


class UploadForm(Schema):
    brand_id: str
    battery_type_ids: list[str] = []


@router.post(
    "/policy-uploads",
    response={200: UploadEnvelope, 403: ErrorEnvelope, 409: ErrorEnvelope, 422: ErrorEnvelope},
    auth=_admin,
)
def create_upload(
    request: HttpRequest,
    form: Form[UploadForm],
    file: File[UploadedFile],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> HttpResponse:
    def handle(ctx: CommandContext) -> UploadOut:
        data, name = _read_pdf(file)
        brand, types = _validated_types(_parse_id(form.brand_id, "Brand"), form.battery_type_ids)
        upload = PolicyUpload.objects.create(brand=brand, uploaded_by=request.auth)
        upload.battery_types.set(types)
        attempt = _store_attempt(upload, 1, data, name)
        ctx.audit(
            target_type="policy_upload",
            target_id=str(upload.pk),
            before=None,
            after={
                "brand_id": brand.pk,
                "battery_type_ids": [t.pk for t in types],
                "file_name": name,
                "size": attempt.size,
                "content_hash": attempt.content_hash,
            },
        )
        return _upload_out(upload)

    payload = _payload(form, file)
    return run_command(request, UPLOAD_CREATE, payload, idempotency_key, handle)


def _payload(form: UploadForm, file: UploadedFile | None) -> dict[str, Any]:
    digest = None
    if file is not None and file.size is not None and file.size <= storage.MAX_PDF_BYTES:
        position = file.tell()
        digest = storage.sha256(file.read())
        file.seek(position)
    return {
        "brand_id": form.brand_id,
        "battery_type_ids": sorted(form.battery_type_ids),
        "file_sha256": digest,
    }


@router.post(
    "/policy-uploads/{upload_id}/reupload",
    response={200: UploadEnvelope, 403: ErrorEnvelope, 409: ErrorEnvelope, 422: ErrorEnvelope},
    auth=_admin,
)
def reupload(
    request: HttpRequest,
    upload_id: str,
    file: File[UploadedFile],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> HttpResponse:
    def handle(ctx: CommandContext) -> UploadOut:
        upload = (
            PolicyUpload.objects.select_for_update()
            .filter(pk=_parse_id(upload_id, "Upload"), deleted_at__isnull=True)
            .first()
        )
        if upload is None:
            raise validation_error("Upload does not exist")
        if upload.status != UploadStatus.INGESTION_FAILED:
            raise validation_error("Only a failed upload can be uploaded again")
        data, name = _read_pdf(file)
        last = upload.attempts.order_by("-number").first()
        number = (last.number if last else 0) + 1
        upload.status = UploadStatus.INGESTING
        upload.save(update_fields=["status"])
        attempt = _store_attempt(upload, number, data, name)
        ctx.audit(
            target_type="policy_upload",
            target_id=str(upload.pk),
            before={"status": UploadStatus.INGESTION_FAILED},
            after={
                "status": UploadStatus.INGESTING,
                "attempt": number,
                "file_name": name,
                "content_hash": attempt.content_hash,
            },
        )
        return _upload_out(upload)

    digest = _payload(UploadForm(brand_id="", battery_type_ids=[]), file)["file_sha256"]
    body = {"upload_id": upload_id, "file_sha256": digest}
    return run_command(request, UPLOAD_REUPLOAD, body, idempotency_key, handle)


@router.get("/policy-uploads", response={200: UploadListEnvelope}, auth=_admin)
def list_uploads(request: HttpRequest) -> dict[str, Any]:
    uploads = (
        PolicyUpload.objects.filter(deleted_at__isnull=True)
        .select_related("brand")
        .order_by("-created_at", "-id")
    )
    return {"ok": True, "result": [_upload_out(u) for u in uploads]}


@router.get(
    "/policy-uploads/{upload_id}",
    response={200: UploadEnvelope, 403: ErrorEnvelope, 422: ErrorEnvelope},
    auth=_admin,
)
def get_upload(request: HttpRequest, upload_id: str) -> dict[str, Any]:
    upload = (
        PolicyUpload.objects.select_related("brand")
        .filter(pk=_parse_id(upload_id, "Upload"), deleted_at__isnull=True)
        .first()
    )
    if upload is None:
        raise Http404
    return {"ok": True, "result": _upload_out(upload)}


# --- internal endpoints used by the AI service -------------------------------------------------


class DownloadUrlOut(Schema):
    path: str


class DownloadUrlEnvelope(Schema):
    ok: Literal[True]
    result: DownloadUrlOut


@router.post(
    "/internal/policy-attempts/{attempt_id}/download-url",
    response={200: DownloadUrlEnvelope, 403: ErrorEnvelope, 409: ErrorEnvelope, 422: ErrorEnvelope},
    auth=service_token,
    include_in_schema=False,
)
def issue_download_url(
    request: HttpRequest,
    attempt_id: str,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> HttpResponse:
    def handle(ctx: CommandContext) -> DownloadUrlOut:
        attempt = UploadAttempt.objects.filter(pk=_parse_id(attempt_id, "Attempt")).first()
        if attempt is None or attempt.status != AttemptStatus.INGESTING:
            raise validation_error("Attempt is not awaiting extraction")
        return DownloadUrlOut(path=storage.signed_file_path(attempt.pk))

    return run_command(
        request, DOWNLOAD_URL, {"attempt_id": attempt_id}, idempotency_key, handle, csrf=False
    )


@router.get("/internal/policy-files/{token}", auth=None, include_in_schema=False)
def download_file(request: HttpRequest, token: str) -> FileResponse:
    attempt_id = storage.attempt_id_from_token(token)
    attempt = UploadAttempt.objects.filter(pk=attempt_id).first() if attempt_id else None
    if attempt is None or attempt.status != AttemptStatus.INGESTING:
        raise Http404
    try:
        handle = attempt.file.open("rb")
    except FileNotFoundError:
        raise Http404 from None
    return FileResponse(handle, content_type="application/pdf")


class ExtractionResultIn(Schema):
    upload_id: int
    attempt_id: int
    outcome: Literal["success", "failed"]
    reason: Literal["unreadable", "empty", "error"] | None = None
    text: str | None = Field(default=None, max_length=MAX_TEXT_CHARACTERS)
    page_offsets: list[int] | None = Field(default=None, max_length=MAX_PAGES)


class ResultOut(Schema):
    upload_id: str
    status: str


class ResultEnvelope(Schema):
    ok: Literal[True]
    result: ResultOut


def _normalize(text: str) -> str:
    text = text.encode("utf-8", "ignore").decode("utf-8")  # drop lone surrogates
    return unicodedata.normalize("NFC", text).replace("\r\n", "\n").replace("\r", "\n")


@router.post(
    "/internal/extraction-results",
    response={200: ResultEnvelope, 403: ErrorEnvelope, 409: ErrorEnvelope, 422: ErrorEnvelope},
    auth=service_token,
    include_in_schema=False,
)
def report_extraction(
    request: HttpRequest,
    payload: ExtractionResultIn,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> HttpResponse:
    def handle(ctx: CommandContext) -> ResultOut:
        attempt = (
            UploadAttempt.objects.select_for_update()
            .select_related("upload")
            .filter(pk=payload.attempt_id, upload_id=payload.upload_id)
            .first()
        )
        if attempt is None:
            raise validation_error("Attempt does not exist")
        upload = PolicyUpload.objects.select_for_update().get(pk=attempt.upload_id)
        if upload.deleted_at is not None:
            return ResultOut(upload_id=str(upload.pk), status=upload.status)
        latest = upload.attempts.order_by("-number").first()
        # A redelivered or stale result changes nothing.
        if attempt.status != AttemptStatus.INGESTING or latest is None or latest.pk != attempt.pk:
            return ResultOut(upload_id=str(upload.pk), status=upload.status)

        text = _normalize(payload.text or "")
        offsets = payload.page_offsets or []
        failed_reason: str | None = None  # a FailureReason value
        if payload.outcome == "failed":
            failed_reason = str(payload.reason or FailureReason.ERROR)
        elif len("".join(text.split())) < MIN_TEXT_CHARACTERS:
            failed_reason = str(FailureReason.EMPTY)  # never report success without text
        elif not _valid_offsets(offsets, len(text)):
            failed_reason = str(FailureReason.ERROR)
        else:
            types = list(upload.battery_types.select_related("category").order_by("pk"))
            if not types or len({t.category_id for t in types}) != 1:
                failed_reason = str(FailureReason.ERROR)  # types changed since the upload

        now = timezone.now()
        attempt.finished_at = now
        if failed_reason is not None:
            attempt.status = AttemptStatus.FAILED
            attempt.failure_reason = failed_reason
            attempt.save(update_fields=["status", "failure_reason", "finished_at"])
            upload.status = UploadStatus.INGESTION_FAILED
            upload.save(update_fields=["status"])
            ctx.audit(
                target_type="policy_upload",
                target_id=str(upload.pk),
                before={"status": UploadStatus.INGESTING},
                after={"status": upload.status, "reason": failed_reason, "attempt": attempt.number},
            )
            return ResultOut(upload_id=str(upload.pk), status=upload.status)

        attempt.text_file.save(f"{attempt.pk}.txt", storage.content_file(text.encode(), "t.txt"))
        attempt.page_offsets = offsets
        attempt.status = AttemptStatus.SUCCEEDED
        attempt.save(update_fields=["status", "text_file", "page_offsets", "finished_at"])
        policy, _ = Policy.objects.get_or_create(
            brand_id=upload.brand_id, category_id=types[0].category_id
        )
        parent = (
            policy.versions.filter(status="approved", deleted_at__isnull=True)
            .order_by("-created_at")
            .first()
        )
        version = PolicyVersion.objects.create(
            policy=policy,
            parent_version=parent,
            upload=upload,
            rule_set=RuleSet().model_dump(mode="json"),
        )
        version.battery_types.set(types)
        upload.status = UploadStatus.READY_FOR_REVIEW
        upload.save(update_fields=["status"])
        ctx.audit(
            target_type="policy_upload",
            target_id=str(upload.pk),
            before={"status": UploadStatus.INGESTING},
            after={
                "status": upload.status,
                "attempt": attempt.number,
                "policy_version_id": version.pk,
                "characters": len(text),
            },
        )
        return ResultOut(upload_id=str(upload.pk), status=upload.status)

    body = payload.model_dump()
    digest = storage.sha256(json.dumps(body, sort_keys=True).encode())[:16]
    key = f"{payload.upload_id}-{payload.attempt_id}-{digest}"
    return run_command(request, EXTRACTION_RESULT, body, idempotency_key or key, handle, csrf=False)


def _valid_offsets(offsets: list[int], length: int) -> bool:
    return (
        all(0 <= o <= length for o in offsets)
        and all(a < b for a, b in zip(offsets, offsets[1:], strict=False))
        and (not offsets or offsets[0] == 0)
    )


api.add_router("", router)
__all__ = ["CommandError", "ErrorCode", "api"]
