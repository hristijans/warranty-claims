from typing import Annotated, Any, Literal

from django.db import IntegrityError, transaction
from django.http import HttpRequest, HttpResponse
from django.utils import timezone
from ninja import Header, NinjaAPI, Router, Schema

from accounts.models import ROLE_ADMIN, ROLE_TECHNICIAN
from accounts.permissions import require_role
from commands.errors import (
    CommandError,
    ErrorCode,
    ErrorEnvelope,
    InUseDetails,
    validation_error,
)
from commands.http import register_command_error_handlers
from commands.service import CommandContext, register_command, run_command

from .models import Brand
from .references import brand_references

api = NinjaAPI(urls_namespace="catalog", docs_url=None, openapi_url=None)
register_command_error_handlers(api)
router = Router()

BRAND_CREATE = register_command("brand.create")
BRAND_UPDATE = register_command("brand.update")
BRAND_DELETE = register_command("brand.delete")

MAX_NAME_LENGTH = 100
_admin = require_role(ROLE_ADMIN)
_signed_in = require_role(ROLE_TECHNICIAN, ROLE_ADMIN)


class BrandIn(Schema):
    name: str


class BrandOut(Schema):
    id: str
    name: str
    created_at: str


class BrandListItem(BrandOut):
    in_use_count: int


class BrandEnvelope(Schema):
    ok: Literal[True]
    result: BrandOut


class BrandListEnvelope(Schema):
    ok: Literal[True]
    result: list[BrandListItem]


def _out(brand: Brand) -> BrandOut:
    return BrandOut(id=str(brand.pk), name=brand.name, created_at=brand.created_at.isoformat())


def _clean_name(raw: str) -> str:
    name = raw.strip()
    if not name:
        raise validation_error("Name is required", "name")
    if len(name) > MAX_NAME_LENGTH:
        raise validation_error(f"Name must be at most {MAX_NAME_LENGTH} characters", "name")
    if "\x00" in name:
        raise validation_error("Name contains invalid characters", "name")
    return name


def _name_taken(name: str, exclude_pk: int | None = None) -> bool:
    taken = Brand.objects.filter(deleted_at__isnull=True, name__iexact=name)
    if exclude_pk is not None:
        taken = taken.exclude(pk=exclude_pk)
    return bool(taken.exists())


def _duplicate_name() -> CommandError:
    return validation_error("A brand with this name already exists", "name")


def _locked_brand(brand_id: str) -> Brand:
    if not (brand_id.isascii() and brand_id.isdigit() and len(brand_id) <= 18):
        raise validation_error("Brand does not exist")
    pk = int(brand_id)
    brand = Brand.objects.select_for_update().filter(pk=pk, deleted_at__isnull=True).first()
    if brand is None:
        raise validation_error("Brand does not exist")
    return brand  # type: ignore[no-any-return]


@router.post(
    "/brands",
    response={200: BrandEnvelope, 403: ErrorEnvelope, 409: ErrorEnvelope, 422: ErrorEnvelope},
    auth=_admin,
)
def create_brand(
    request: HttpRequest,
    payload: BrandIn,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> HttpResponse:
    def handle(ctx: CommandContext) -> BrandOut:
        name = _clean_name(payload.name)
        if _name_taken(name):
            raise _duplicate_name()
        try:
            with transaction.atomic():
                brand = Brand.objects.create(name=name)
        except IntegrityError:
            raise _duplicate_name() from None
        ctx.audit(
            target_type="brand", target_id=str(brand.pk), before=None, after={"name": brand.name}
        )
        return _out(brand)

    return run_command(request, BRAND_CREATE, {"name": payload.name}, idempotency_key, handle)


@router.patch(
    "/brands/{brand_id}",
    response={200: BrandEnvelope, 403: ErrorEnvelope, 409: ErrorEnvelope, 422: ErrorEnvelope},
    auth=_admin,
)
def update_brand(
    request: HttpRequest,
    brand_id: str,
    payload: BrandIn,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> HttpResponse:
    def handle(ctx: CommandContext) -> BrandOut:
        brand = _locked_brand(brand_id)
        name = _clean_name(payload.name)
        if _name_taken(name, exclude_pk=brand.pk):
            raise _duplicate_name()
        before = {"name": brand.name}
        brand.name = name
        brand.updated_at = timezone.now()
        try:
            with transaction.atomic():
                brand.save(update_fields=["name", "updated_at"])
        except IntegrityError:
            raise _duplicate_name() from None
        ctx.audit(target_type="brand", target_id=str(brand.pk), before=before, after={"name": name})
        return _out(brand)

    body: dict[str, Any] = {"id": brand_id, "name": payload.name}
    return run_command(request, BRAND_UPDATE, body, idempotency_key, handle)


@router.delete(
    "/brands/{brand_id}",
    response={200: BrandEnvelope, 403: ErrorEnvelope, 409: ErrorEnvelope, 422: ErrorEnvelope},
    auth=_admin,
)
def delete_brand(
    request: HttpRequest,
    brand_id: str,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> HttpResponse:
    def handle(ctx: CommandContext) -> BrandOut:
        brand = _locked_brand(brand_id)
        usages = brand_references.usages(brand.pk)
        if usages:
            first = usages[0]
            raise CommandError(
                ErrorCode.IN_USE,
                f"In use by {first.count} {first.things}",
                InUseDetails(count=first.count, things=first.things),
            )
        now = timezone.now()
        brand.deleted_at = now
        brand.updated_at = now
        brand.save(update_fields=["deleted_at", "updated_at"])
        ctx.audit(
            target_type="brand",
            target_id=str(brand.pk),
            before={"name": brand.name, "deleted_at": None},
            after={"name": brand.name, "deleted_at": now.isoformat()},
        )
        return _out(brand)

    return run_command(request, BRAND_DELETE, {"id": brand_id}, idempotency_key, handle)


@router.get("/brands", response={200: BrandListEnvelope}, auth=_signed_in)
def list_brands(request: HttpRequest) -> dict[str, Any]:
    brands = Brand.objects.filter(deleted_at__isnull=True).order_by("-created_at", "-id")
    return {
        "ok": True,
        "result": [
            BrandListItem(
                **_out(brand).model_dump(), in_use_count=brand_references.in_use_count(brand.pk)
            )
            for brand in brands
        ],
    }


api.add_router("", router)
