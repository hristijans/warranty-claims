"""Claims: admit a battery pinned to the policy version that is Active at that moment."""

import datetime
from typing import Annotated, Any, Literal
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db import connection, transaction
from django.db.models.functions import Lower
from django.http import Http404, HttpRequest, HttpResponse
from ninja import Header, NinjaAPI, Query, Router, Schema

from accounts.errors import ForbiddenPrincipal
from accounts.models import ROLE_TECHNICIAN, User
from accounts.permissions import require_role
from catalog.models import BatteryType, Brand
from commands.errors import ErrorEnvelope, validation_error
from commands.http import register_command_error_handlers
from commands.service import CommandContext, register_command, run_command
from customers.models import Customer
from policies.models import PolicyCoverage

from .models import Claim

api = NinjaAPI(urls_namespace="claims", docs_url=None, openapi_url=None)
register_command_error_handlers(api)
router = Router()

CLAIM_ADMIT = register_command("claim.admit")

MAX_SERIAL = 100
_technician = require_role(ROLE_TECHNICIAN)


class AdmitIn(Schema):
    brand_id: str
    battery_type_id: str
    serial_number: str
    purchase_date: str
    customer_id: str


class NamedRef(Schema):
    id: str
    name: str


class ClaimOut(Schema):
    id: str
    claim_id: str
    status: Literal["opened"]
    brand: NamedRef
    battery_type: NamedRef
    serial_number: str
    purchase_date: str
    as_of_date: str
    policy_version_id: str
    customer: NamedRef
    created_at: str


class ClaimEnvelope(Schema):
    ok: Literal[True]
    result: ClaimOut


class SerialCount(Schema):
    count: int


class SerialCountEnvelope(Schema):
    ok: Literal[True]
    result: SerialCount


class Covered(Schema):
    covered: bool


class CoveredEnvelope(Schema):
    ok: Literal[True]
    result: Covered


class PairQuery(Schema):
    brand_id: str
    battery_type_id: str


class SerialQuery(Schema):
    brand_id: str
    serial: str


def _out(c: Claim) -> ClaimOut:
    return ClaimOut(
        id=str(c.pk),
        claim_id=str(c.claim_id),
        status="opened",
        brand=NamedRef(id=str(c.brand_id), name=c.brand.name),
        battery_type=NamedRef(id=str(c.battery_type_id), name=c.battery_type.name),
        serial_number=c.serial_number,
        purchase_date=c.purchase_date.isoformat(),
        as_of_date=c.as_of_date.isoformat(),
        policy_version_id=str(c.policy_version_id),
        customer=NamedRef(id=str(c.customer_id), name=c.customer.name),
        created_at=c.created_at.isoformat(),
    )


def shop_today() -> datetime.date:
    return datetime.datetime.now(ZoneInfo(settings.SHOP_TIME_ZONE)).date()


def _pk(raw: str) -> int | None:
    return int(raw) if raw.isascii() and raw.isdigit() and len(raw) <= 18 else None


def _locked_version_id(brand_id: int, type_id: int) -> int | None:
    """Active version for the pair, read FOR SHARE so an approval waits for this commit."""
    with connection.cursor() as cur:
        cur.execute(
            f"SELECT version_id FROM {PolicyCoverage._meta.db_table} "  # noqa: S608 (table name)
            "WHERE brand_id = %s AND battery_type_id = %s FOR SHARE",
            [brand_id, type_id],
        )
        row = cur.fetchone()
    return int(row[0]) if row else None


@router.post(
    "/claims",
    response={200: ClaimEnvelope, 403: ErrorEnvelope, 422: ErrorEnvelope},
    auth=_technician,
)
def admit_claim(
    request: HttpRequest,
    payload: AdmitIn,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> HttpResponse:
    def handle(ctx: CommandContext) -> ClaimOut:
        user: User = request.auth
        as_of = shop_today()
        serial = payload.serial_number.strip()
        if not serial:
            raise validation_error("Serial number is required", "serial_number")
        if len(serial) > MAX_SERIAL or "\x00" in serial:
            raise validation_error(
                f"Serial number must be at most {MAX_SERIAL} characters", "serial_number"
            )
        try:
            purchased = datetime.date.fromisoformat(payload.purchase_date.strip())
        except ValueError:
            raise validation_error("Enter a valid purchase date", "purchase_date") from None
        if purchased > as_of:
            raise validation_error("Purchase date cannot be in the future", "purchase_date")

        brand_pk, type_pk, customer_pk = (
            _pk(payload.brand_id),
            _pk(payload.battery_type_id),
            _pk(payload.customer_id),
        )
        brand = (
            Brand.objects.filter(pk=brand_pk, deleted_at__isnull=True).first() if brand_pk else None
        )
        kind = (
            BatteryType.objects.filter(
                pk=type_pk, brand_id=brand_pk, deleted_at__isnull=True
            ).first()
            if type_pk and brand_pk
            else None
        )
        if brand is None or kind is None:
            raise validation_error(
                "Brand or type not set up. Ask an admin to add it.", "battery_type_id"
            )
        customer = Customer.objects.filter(pk=customer_pk).first() if customer_pk else None
        if customer is None:
            raise validation_error("Choose a customer", "customer_id")

        version_id = _locked_version_id(brand.pk, kind.pk)
        if version_id is None:
            raise validation_error(
                f"No active policy for {brand.name} / {kind.name}. Ask an admin to approve one.",
                "battery_type_id",
            )
        with transaction.atomic():
            claim = Claim.objects.create(
                owner=user,
                customer=customer,
                brand=brand,
                battery_type=kind,
                serial_number=serial,
                purchase_date=purchased,
                as_of_date=as_of,
                policy_version_id=version_id,
            )
            claim.claim_id = f"CL-{claim.pk:06d}"
            claim.save(update_fields=["claim_id"])
        # Ids only: never a customer contact value.
        ctx.audit(
            target_type="claim",
            target_id=str(claim.pk),
            before=None,
            after={
                "claim_id": claim.claim_id,
                "customer_id": str(customer.pk),
                "policy_version_id": str(version_id),
                "brand_id": str(brand.pk),
                "battery_type_id": str(kind.pk),
            },
        )
        return _out(claim)

    body: dict[str, Any] = payload.model_dump()
    return run_command(request, CLAIM_ADMIT, body, idempotency_key, handle)


@router.get("/claims/serial-count", response={200: SerialCountEnvelope}, auth=_technician)
def serial_count(request: HttpRequest, params: Query[SerialQuery]) -> dict[str, Any]:
    """Live claims sharing this serial on the brand. A count only: no ids, owners or links."""
    brand_pk = _pk(params.brand_id)
    serial = params.serial.strip()
    count = 0
    if brand_pk and serial:
        count = (
            Claim.objects.filter(brand_id=brand_pk, deleted_at__isnull=True)
            .annotate(s=Lower("serial_number"))
            .filter(s=serial.lower())
            .count()
        )
    return {"ok": True, "result": {"count": count}}


@router.get("/claims/policy-check", response={200: CoveredEnvelope}, auth=_technician)
def policy_check(request: HttpRequest, params: Query[PairQuery]) -> dict[str, Any]:
    """Whether the pair has an Active policy version, so the form can say so before admitting."""
    brand_pk, type_pk = _pk(params.brand_id), _pk(params.battery_type_id)
    covered = bool(
        brand_pk
        and type_pk
        and PolicyCoverage.objects.filter(brand_id=brand_pk, battery_type_id=type_pk).exists()
    )
    return {"ok": True, "result": {"covered": covered}}


@router.get("/claims/{claim_id}", response={200: ClaimEnvelope}, auth=_technician)
def get_claim(request: HttpRequest, claim_id: str) -> dict[str, Any]:
    pk = _pk(claim_id)
    claim = (
        Claim.objects.select_related("brand", "battery_type", "customer")
        .filter(pk=pk, deleted_at__isnull=True)
        .first()
        if pk
        else None
    )
    if claim is None:
        raise Http404
    if claim.owner_id != request.auth.pk:
        raise ForbiddenPrincipal
    return {"ok": True, "result": _out(claim)}


api.add_router("", router)
