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

from .models import BatteryType, Brand, Category
from .references import battery_type_references, brand_references

api = NinjaAPI(urls_namespace="catalog", docs_url=None, openapi_url=None)
register_command_error_handlers(api)
router = Router()

BRAND_CREATE = register_command("brand.create")
BRAND_UPDATE = register_command("brand.update")
BRAND_DELETE = register_command("brand.delete")
BATTERY_TYPE_CREATE = register_command("battery_type.create")
BATTERY_TYPE_UPDATE = register_command("battery_type.update")
BATTERY_TYPE_DELETE = register_command("battery_type.delete")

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


class BatteryTypeIn(Schema):
    name: str
    brand_id: str
    category_id: str


class BatteryTypeUpdateIn(Schema):
    name: str
    brand_id: str | None = None  # omitted means unchanged
    category_id: str | None = None


class BatteryTypeOut(Schema):
    id: str
    name: str
    brand_id: str
    category_id: str
    created_at: str


class BatteryTypeListItem(BatteryTypeOut):
    in_use_count: int


class BatteryTypeEnvelope(Schema):
    ok: Literal[True]
    result: BatteryTypeOut


class BatteryTypeListEnvelope(Schema):
    ok: Literal[True]
    result: list[BatteryTypeListItem]


class CategoryOut(Schema):
    id: str
    name: str


class CategoryListEnvelope(Schema):
    ok: Literal[True]
    result: list[CategoryOut]


def _type_out(battery_type: BatteryType) -> BatteryTypeOut:
    return BatteryTypeOut(
        id=str(battery_type.pk),
        name=battery_type.name,
        brand_id=str(battery_type.brand_id),
        category_id=str(battery_type.category_id),
        created_at=battery_type.created_at.isoformat(),
    )


def _parse_id(raw: str) -> int | None:
    if raw.isascii() and raw.isdigit() and len(raw) <= 18:
        return int(raw)
    return None


def _type_name_taken(name: str, brand_id: int, category_id: int, exclude_pk: int | None) -> bool:
    taken = BatteryType.objects.filter(
        deleted_at__isnull=True, name__iexact=name, brand_id=brand_id, category_id=category_id
    )
    if exclude_pk is not None:
        taken = taken.exclude(pk=exclude_pk)
    return bool(taken.exists())


def _duplicate_type() -> CommandError:
    return validation_error(
        "A battery type with this name already exists for this brand and category", "name"
    )


def _live_brand_for_write(raw: str) -> Brand:
    """Lock the brand row so a concurrent brand delete cannot interleave with the write."""
    pk = _parse_id(raw)
    brand = (
        Brand.objects.select_for_update().filter(pk=pk, deleted_at__isnull=True).first()
        if pk is not None
        else None
    )
    if brand is None:
        raise validation_error("Brand does not exist", "brand_id")
    return brand  # type: ignore[no-any-return]


def _category(raw: str) -> Category:
    pk = _parse_id(raw)
    category = Category.objects.filter(pk=pk).first() if pk is not None else None
    if category is None:
        raise validation_error("Category does not exist", "category_id")
    return category  # type: ignore[no-any-return]


def _locked_type(type_id: str) -> BatteryType:
    pk = _parse_id(type_id)
    battery_type = (
        BatteryType.objects.select_for_update().filter(pk=pk, deleted_at__isnull=True).first()
        if pk is not None
        else None
    )
    if battery_type is None:
        raise validation_error("Battery type does not exist")
    return battery_type  # type: ignore[no-any-return]


def _in_use(usages: list[Any]) -> CommandError:
    first = usages[0]
    return CommandError(
        ErrorCode.IN_USE,
        f"In use by {first.count} {first.things}",
        InUseDetails(count=first.count, things=first.things),
    )


_TYPE_RESPONSES = {
    200: BatteryTypeEnvelope,
    403: ErrorEnvelope,
    409: ErrorEnvelope,
    422: ErrorEnvelope,
}


@router.post("/battery-types", response=_TYPE_RESPONSES, auth=_admin)
def create_battery_type(
    request: HttpRequest,
    payload: BatteryTypeIn,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> HttpResponse:
    def handle(ctx: CommandContext) -> BatteryTypeOut:
        name = _clean_name(payload.name)
        brand = _live_brand_for_write(payload.brand_id)
        category = _category(payload.category_id)
        if _type_name_taken(name, brand.pk, category.pk, None):
            raise _duplicate_type()
        try:
            with transaction.atomic():
                battery_type = BatteryType.objects.create(
                    name=name, brand_id=brand.pk, category_id=category.pk
                )
        except IntegrityError:
            raise _duplicate_type() from None
        ctx.audit(
            target_type="battery_type",
            target_id=str(battery_type.pk),
            before=None,
            after={"name": name, "brand_id": brand.pk, "category_id": category.pk},
        )
        return _type_out(battery_type)

    body: dict[str, Any] = payload.model_dump()
    return run_command(request, BATTERY_TYPE_CREATE, body, idempotency_key, handle)


@router.patch("/battery-types/{type_id}", response=_TYPE_RESPONSES, auth=_admin)
def update_battery_type(
    request: HttpRequest,
    type_id: str,
    payload: BatteryTypeUpdateIn,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> HttpResponse:
    def handle(ctx: CommandContext) -> BatteryTypeOut:
        battery_type = _locked_type(type_id)
        name = _clean_name(payload.name)
        brand_raw = payload.brand_id if payload.brand_id is not None else str(battery_type.brand_id)
        category_raw = (
            payload.category_id
            if payload.category_id is not None
            else str(battery_type.category_id)
        )
        brand = _live_brand_for_write(brand_raw)
        category = _category(category_raw)
        moved = (brand.pk, category.pk) != (battery_type.brand_id, battery_type.category_id)
        if moved:
            usages = battery_type_references.usages(battery_type.pk)
            if usages:
                raise _in_use(usages)
        if _type_name_taken(name, brand.pk, category.pk, battery_type.pk):
            raise _duplicate_type()
        before = {
            "name": battery_type.name,
            "brand_id": battery_type.brand_id,
            "category_id": battery_type.category_id,
        }
        battery_type.name = name
        battery_type.brand_id = brand.pk
        battery_type.category_id = category.pk
        battery_type.updated_at = timezone.now()
        try:
            with transaction.atomic():
                battery_type.save(update_fields=["name", "brand", "category", "updated_at"])
        except IntegrityError:
            raise _duplicate_type() from None
        ctx.audit(
            target_type="battery_type",
            target_id=str(battery_type.pk),
            before=before,
            after={"name": name, "brand_id": brand.pk, "category_id": category.pk},
        )
        return _type_out(battery_type)

    body: dict[str, Any] = {"id": type_id, **payload.model_dump()}
    return run_command(request, BATTERY_TYPE_UPDATE, body, idempotency_key, handle)


@router.delete("/battery-types/{type_id}", response=_TYPE_RESPONSES, auth=_admin)
def delete_battery_type(
    request: HttpRequest,
    type_id: str,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> HttpResponse:
    def handle(ctx: CommandContext) -> BatteryTypeOut:
        battery_type = _locked_type(type_id)
        usages = battery_type_references.usages(battery_type.pk)
        if usages:
            raise _in_use(usages)
        now = timezone.now()
        battery_type.deleted_at = now
        battery_type.updated_at = now
        battery_type.save(update_fields=["deleted_at", "updated_at"])
        ctx.audit(
            target_type="battery_type",
            target_id=str(battery_type.pk),
            before={"name": battery_type.name, "deleted_at": None},
            after={"name": battery_type.name, "deleted_at": now.isoformat()},
        )
        return _type_out(battery_type)

    return run_command(request, BATTERY_TYPE_DELETE, {"id": type_id}, idempotency_key, handle)


@router.get("/battery-types", response={200: BatteryTypeListEnvelope}, auth=_signed_in)
def list_battery_types(request: HttpRequest, brand_id: str | None = None) -> dict[str, Any]:
    types = BatteryType.objects.filter(deleted_at__isnull=True)
    if brand_id is not None:
        pk = _parse_id(brand_id)
        types = types.filter(brand_id=pk) if pk is not None else types.none()
    return {
        "ok": True,
        "result": [
            BatteryTypeListItem(
                **_type_out(t).model_dump(), in_use_count=battery_type_references.in_use_count(t.pk)
            )
            for t in types.order_by("-created_at", "-id")
        ],
    }


@router.get("/categories", response={200: CategoryListEnvelope}, auth=_signed_in)
def list_categories(request: HttpRequest) -> dict[str, Any]:
    return {
        "ok": True,
        "result": [
            CategoryOut(id=str(c.pk), name=c.name) for c in Category.objects.order_by("name", "id")
        ],
    }


api.add_router("", router)
