"""Claim photos: upload, attach, replace, remove, and a time-limited owner-only download."""

from typing import Annotated, Any, Literal

from django.core.files.base import ContentFile
from django.db import transaction
from django.http import FileResponse, Http404, HttpRequest, HttpResponse
from django.utils import timezone
from ninja import File, Header, Router, Schema, UploadedFile

from accounts.errors import ForbiddenPrincipal
from accounts.models import ROLE_ADMIN, ROLE_TECHNICIAN, User
from accounts.permissions import require_role
from commands.errors import CommandError, ErrorCode, ErrorEnvelope, validation_error
from commands.service import CommandContext, register_command, run_command

from . import photos
from .common import ClaimEnvelope, ClaimOut, PhotoOut, out, photo_out, pk
from .models import Claim, ClaimPhoto

router = Router()

PHOTO_UPLOAD = register_command("claim_photo.upload")
PHOTO_SET = register_command("claim.photo_set")
PHOTO_REMOVE = register_command("claim.photo_remove")

_technician = require_role(ROLE_TECHNICIAN)
_staff = require_role(ROLE_TECHNICIAN, ROLE_ADMIN)
# Statuses in which the owner may still change the photo (later epics add the rest).
_OPEN = {"opened", "gathering_evidence"}
_STATUS_LABEL = {
    "opened": "in progress",
    "gathering_evidence": "gathering evidence",
    "awaiting_admin_decision": "awaiting an admin decision",
    "decided": "decided",
}


class PhotoEnvelope(Schema):
    ok: Literal[True]
    result: PhotoOut


class PhotoUrl(Schema):
    url: str


class PhotoUrlEnvelope(Schema):
    ok: Literal[True]
    result: PhotoUrl


class PhotoSetIn(Schema):
    photo_id: str


def _display_name(raw: str | None) -> str:
    name = (raw or "photo").replace("\\", "/").rsplit("/", 1)[-1].strip()
    return "".join(ch for ch in name if ch.isprintable())[:100] or "photo"


@router.post(
    "/claim-photos",
    response={200: PhotoEnvelope, 403: ErrorEnvelope, 422: ErrorEnvelope},
    auth=_technician,
)
def upload_photo(
    request: HttpRequest,
    file: File[UploadedFile],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> HttpResponse:
    raw = b""
    if file.size is not None and file.size <= photos.MAX_PHOTO_BYTES:
        raw = file.read()

    def handle(ctx: CommandContext) -> PhotoOut:
        if file.size is None or file.size > photos.MAX_PHOTO_BYTES:
            raise validation_error("File is too large (max 10 MB).", "file")
        try:
            clean = photos.clean(raw)
        except photos.NotAnImage as exc:
            raise validation_error(str(exc), "file") from None
        user: User = request.auth
        photo = ClaimPhoto(
            owner=user,
            display_name=_display_name(file.name),
            content_type=clean.content_type,
            size=len(clean.data),
        )
        photo.file.save(clean.name, ContentFile(clean.data), save=False)
        photo.save()
        ctx.audit(
            target_type="claim_photo",
            target_id=str(photo.pk),
            before=None,
            after={"size": photo.size, "content_type": photo.content_type},
        )
        return photo_out(photo)

    import hashlib

    body = {"sha256": hashlib.sha256(raw).hexdigest(), "size": file.size}
    return run_command(request, PHOTO_UPLOAD, body, idempotency_key, handle)


def _open_claim(claim_id: str, user: User) -> Claim:
    pk_ = pk(claim_id)
    claim = (
        Claim.objects.select_for_update().filter(pk=pk_, deleted_at__isnull=True).first()
        if pk_
        else None
    )
    if claim is None:
        raise validation_error("Claim does not exist")
    if claim.owner_id != user.pk:
        raise CommandError(ErrorCode.FORBIDDEN_PRINCIPAL, "Role not permitted")
    status: str = claim.status
    if status not in _OPEN:
        label = _STATUS_LABEL.get(claim.status, claim.status)
        raise validation_error(f"The photo cannot change while the claim is {label}.")
    found: Claim = claim
    return found


@router.post(
    "/claims/{claim_id}/photo",
    response={200: ClaimEnvelope, 403: ErrorEnvelope, 422: ErrorEnvelope},
    auth=_technician,
)
def set_photo(
    request: HttpRequest,
    claim_id: str,
    payload: PhotoSetIn,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> HttpResponse:
    def handle(ctx: CommandContext) -> ClaimOut:
        user: User = request.auth
        claim = _open_claim(claim_id, user)
        photo_pk = pk(payload.photo_id)
        photo = (
            ClaimPhoto.objects.select_for_update()
            .filter(pk=photo_pk, owner=user, claim__isnull=True, detached_at__isnull=True)
            .first()
            if photo_pk
            else None
        )
        if photo is None:
            raise validation_error("The photo is no longer available. Upload it again.", "photo_id")
        replaced = list(claim.photos.select_for_update().filter(detached_at__isnull=True))
        now = timezone.now()
        with transaction.atomic():
            for old in replaced:
                old.detached_at = now
                old.save(update_fields=["detached_at"])
            photo.claim = claim
            photo.save(update_fields=["claim"])
        ctx.audit(
            target_type="claim",
            target_id=str(claim.pk),
            before={"photo_ids": [str(p.pk) for p in replaced]},
            after={"photo_ids": [str(photo.pk)]},
        )
        return out(claim)

    body: dict[str, Any] = {"claim_id": claim_id, "photo_id": payload.photo_id}
    return run_command(request, PHOTO_SET, body, idempotency_key, handle)


@router.delete(
    "/claims/{claim_id}/photo",
    response={200: ClaimEnvelope, 403: ErrorEnvelope, 422: ErrorEnvelope},
    auth=_technician,
)
def remove_photo(
    request: HttpRequest,
    claim_id: str,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> HttpResponse:
    def handle(ctx: CommandContext) -> ClaimOut:
        user: User = request.auth
        claim = _open_claim(claim_id, user)
        current = list(claim.photos.select_for_update().filter(detached_at__isnull=True))
        if not current:
            raise validation_error("The claim has no photo")
        now = timezone.now()
        for old in current:
            old.detached_at = now
            old.save(update_fields=["detached_at"])
        ctx.audit(
            target_type="claim",
            target_id=str(claim.pk),
            before={"photo_ids": [str(p.pk) for p in current]},
            after={"photo_ids": []},
        )
        return out(claim)

    return run_command(request, PHOTO_REMOVE, {"claim_id": claim_id}, idempotency_key, handle)


def _readable_photo(photo_id: int, user: User) -> ClaimPhoto:
    """A Technician's own photo, or any live photo for an Admin (read only)."""
    photo: ClaimPhoto | None = (
        ClaimPhoto.objects.filter(pk=photo_id, detached_at__isnull=True)
        .exclude(claim__deleted_at__isnull=False)
        .exclude(inspection__claim__deleted_at__isnull=False)
        .first()
    )
    if photo is None:
        raise Http404
    if user.role != ROLE_ADMIN and photo.owner_id != user.pk:
        raise ForbiddenPrincipal
    return photo


@router.get("/claim-photos/{photo_id}/url", response={200: PhotoUrlEnvelope}, auth=_staff)
def photo_url(request: HttpRequest, photo_id: str) -> dict[str, Any]:
    pk_ = pk(photo_id)
    if pk_ is None:
        raise Http404
    photo = _readable_photo(pk_, request.auth)
    return {
        "ok": True,
        "result": {"url": f"/api/claim-photos/file/{photos.signed_token(photo.pk)}"},
    }


@router.get("/claim-photos/file/{token}", auth=_staff)
def photo_file(request: HttpRequest, token: str) -> FileResponse:
    pk_ = photos.photo_id_from_token(token)
    if pk_ is None:
        raise Http404
    photo = _readable_photo(pk_, request.auth)
    try:
        handle = photo.file.open("rb")
    except FileNotFoundError:
        raise Http404 from None
    response = FileResponse(handle, content_type=photo.content_type)
    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    return response
