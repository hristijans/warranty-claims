"""Claims: admit a battery pinned to the policy version that is Active at that moment."""

import datetime
from typing import Annotated, Any, Literal
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db import connection, transaction
from django.db.models import Q
from django.db.models.functions import Lower
from django.http import Http404, HttpRequest, HttpResponse
from django.utils import timezone
from ninja import Header, NinjaAPI, Query, Router, Schema

from accounts.errors import ForbiddenPrincipal
from accounts.models import ROLE_ADMIN, ROLE_TECHNICIAN, User
from accounts.permissions import require_role
from catalog.models import BatteryType, Brand
from commands.errors import CommandError, ErrorCode, ErrorEnvelope, validation_error
from commands.http import register_command_error_handlers
from commands.service import CommandContext, register_command, run_command
from customers.models import Customer
from policies.models import PolicyCoverage

from .common import ClaimEnvelope, ClaimOut, ClaimPageEnvelope, listed
from .common import out as _out
from .common import pk as _pk
from .common import row as _row
from .models import Claim, ClaimPhoto

api = NinjaAPI(urls_namespace="claims", docs_url=None, openapi_url=None)
register_command_error_handlers(api)
router = Router()

CLAIM_ADMIT = register_command("claim.admit")
CLAIM_DELETE = register_command("claim.delete")

PAGE_SIZE = 25
# A claim can be deleted only before it is submitted for, or given, a decision.
_DELETABLE = {"opened", "gathering_evidence"}
_STATUS_LABEL = {
    "awaiting_admin_decision": "awaiting an admin decision",
    "decided": "decided",
}

MAX_SERIAL = 100
_technician = require_role(ROLE_TECHNICIAN)
_staff = require_role(ROLE_TECHNICIAN, ROLE_ADMIN)
_admin = require_role(ROLE_ADMIN)


class AdmitIn(Schema):
    brand_id: str
    battery_type_id: str
    serial_number: str
    purchase_date: str
    customer_id: str
    photo_id: str | None = None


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


def shop_today() -> datetime.date:
    return datetime.datetime.now(ZoneInfo(settings.SHOP_TIME_ZONE)).date()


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
        customer = (
            # NO KEY UPDATE conflicts with customer.delete's FOR UPDATE, so one of the two waits.
            Customer.objects.select_for_update(no_key=True).filter(pk=customer_pk).first()
            if customer_pk
            else None
        )
        if customer is None:
            raise validation_error("Choose a customer", "customer_id")

        photo = None
        if payload.photo_id is not None:
            photo_pk = _pk(payload.photo_id)
            photo = (
                ClaimPhoto.objects.select_for_update()
                .filter(pk=photo_pk, owner=user, claim__isnull=True, detached_at__isnull=True)
                .first()
                if photo_pk
                else None
            )
            if photo is None:
                raise validation_error(
                    "The photo is no longer available. Upload it again.", "photo_id"
                )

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
            if photo is not None:
                photo.claim = claim
                photo.save(update_fields=["claim"])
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
                "has_photo": photo is not None,
                "photo_id": str(photo.pk) if photo else None,
            },
        )
        return _out(claim)

    body: dict[str, Any] = payload.model_dump()
    return run_command(request, CLAIM_ADMIT, body, idempotency_key, handle)


class ListQuery(Schema):
    q: str = ""
    page: int = 1
    size: int = PAGE_SIZE


def _page(
    qs: Any,
    term: str,
    page: int,
    size: int,
    *,
    technician_name: bool,
    order: tuple[str, ...] = ("-created_at", "-id"),
) -> dict[str, Any]:
    """Search, order and page a claim queryset. The search text is never logged or audited."""
    term = term.replace("\x00", "").strip()
    if term:
        match = (
            Q(claim_id__icontains=term)
            | Q(serial_number__icontains=term)
            | Q(customer__name__icontains=term)
            | Q(brand__name__icontains=term)
            | Q(battery_type__name__icontains=term)
        )
        if technician_name:
            match |= Q(owner__username__icontains=term)
        qs = qs.filter(match)
    total = qs.count()
    size = min(max(size, 1), PAGE_SIZE)
    pages = max(1, -(-total // size))
    page = min(max(page, 1), pages)
    rows = qs.order_by(*order)[(page - 1) * size : page * size]
    return {
        "ok": True,
        "result": {
            "items": [_row(c) for c in rows],
            "total": total,
            "page": page,
            "page_size": size,
        },
    }


@router.get("/claims", response={200: ClaimPageEnvelope}, auth=_technician)
def list_claims(request: HttpRequest, params: Query[ListQuery]) -> dict[str, Any]:
    """The caller's own claims, newest first."""
    qs = listed(Claim.objects.filter(owner=request.auth))
    return _page(qs, params.q, params.page, params.size, technician_name=False)


@router.get("/claims/all", response={200: ClaimPageEnvelope}, auth=_admin)
def list_all_claims(request: HttpRequest, params: Query[ListQuery]) -> dict[str, Any]:
    """Every non-deleted claim from every Technician, newest first (Admin only)."""
    return _page(
        listed(Claim.objects.all()), params.q, params.page, params.size, technician_name=True
    )


@router.get("/claims/awaiting-review", response={200: ClaimPageEnvelope}, auth=_admin)
def awaiting_review(request: HttpRequest, params: Query[ListQuery]) -> dict[str, Any]:
    """Escalated claims waiting for an Admin, longest-waiting first (Admin only)."""
    qs = listed(Claim.objects.filter(status="awaiting_admin_decision"))
    return _page(
        qs,
        params.q,
        params.page,
        params.size,
        technician_name=True,
        order=("escalated_at", "id"),
    )


class ByCustomerQuery(Schema):
    customer_id: str
    page: int = 1


@router.get("/claims/by-customer", response={200: ClaimPageEnvelope}, auth=_staff)
def claims_by_customer(request: HttpRequest, params: Query[ByCustomerQuery]) -> dict[str, Any]:
    """A customer's non-deleted claims: a Technician sees their own, an Admin sees all."""
    customer_pk = _pk(params.customer_id)
    qs = listed(Claim.objects.filter(customer_id=customer_pk or 0))
    user: User = request.auth
    if user.role != ROLE_ADMIN:
        qs = qs.filter(owner=user)
    total = qs.count()
    pages = max(1, -(-total // PAGE_SIZE))
    page = min(max(params.page, 1), pages)
    rows = qs.order_by("-created_at", "-id")[(page - 1) * PAGE_SIZE : page * PAGE_SIZE]
    return {
        "ok": True,
        "result": {
            "items": [_row(c) for c in rows],
            "total": total,
            "page": page,
            "page_size": PAGE_SIZE,
        },
    }


@router.get("/claims/serial-count", response={200: SerialCountEnvelope}, auth=_technician)
def serial_count(request: HttpRequest, params: Query[SerialQuery]) -> dict[str, Any]:
    """Live claims sharing this serial on the brand. A count only: no ids, owners or links."""
    brand_pk = _pk(params.brand_id)
    serial = params.serial.replace("\x00", "").strip()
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


@router.get("/claims/{claim_id}", response={200: ClaimEnvelope}, auth=_staff)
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
    if request.auth.role != ROLE_ADMIN and claim.owner_id != request.auth.pk:
        raise ForbiddenPrincipal  # an Admin may read any claim, never change it
    return {"ok": True, "result": _out(claim)}


# Parameterised paths come last so they never shadow /claims/serial-count and friends.
@router.delete(
    "/claims/{claim_id}",
    response={200: ClaimEnvelope, 403: ErrorEnvelope, 422: ErrorEnvelope},
    auth=_technician,
)
def delete_claim(
    request: HttpRequest,
    claim_id: str,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> HttpResponse:
    def handle(ctx: CommandContext) -> ClaimOut:
        pk = _pk(claim_id)
        claim = (
            Claim.objects.select_for_update(of=("self",))
            .select_related("brand", "battery_type", "customer")
            .filter(pk=pk)
            .first()
            if pk
            else None
        )
        if claim is None:
            raise validation_error("Claim does not exist")
        if claim.owner_id != request.auth.pk:
            raise CommandError(ErrorCode.FORBIDDEN_PRINCIPAL, "Role not permitted")
        status: str = claim.status
        if status not in _DELETABLE:
            label = _STATUS_LABEL.get(status, status)
            raise validation_error(f"A claim that is {label} cannot be deleted.")
        now = timezone.now()
        claim.deleted_at = now
        claim.save(update_fields=["deleted_at"])
        # The photo goes with the claim: detached now, removed by the 24-hour cleanup.
        ClaimPhoto.objects.filter(claim=claim, detached_at__isnull=True).update(detached_at=now)
        ClaimPhoto.objects.filter(inspection__claim=claim, detached_at__isnull=True).update(
            detached_at=now
        )
        ctx.audit(
            target_type="claim",
            target_id=str(claim.pk),
            before=None,
            after={"claim_id": claim.claim_id, "deleted": True},
        )
        return _out(claim)

    return run_command(request, CLAIM_DELETE, {"claim_id": claim_id}, idempotency_key, handle)


api.add_router("", router)

from .photo_api import router as photo_router  # noqa: E402

api.add_router("", photo_router)

from .inspection_api import router as inspection_router  # noqa: E402

api.add_router("", inspection_router)

from .answer_api import router as answer_router  # noqa: E402

api.add_router("", answer_router)

from .policy_api import router as policy_router  # noqa: E402

api.add_router("", policy_router)

from .submit_api import router as submit_router  # noqa: E402

api.add_router("", submit_router)

from .outcome_api import router as outcome_router  # noqa: E402

api.add_router("", outcome_router)

from .escalation_api import router as escalation_router  # noqa: E402

api.add_router("", escalation_router)

from .proposal_api import router as proposal_router  # noqa: E402

api.add_router("", proposal_router)

from .chat_token_api import router as chat_token_router  # noqa: E402

api.add_router("", chat_token_router)
