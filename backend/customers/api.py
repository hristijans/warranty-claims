"""Customers: search, view, create, edit. Contact data never reaches audit rows or logs."""

import re
from typing import Annotated, Any, Literal

from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import transaction
from django.db.models import Q
from django.http import Http404, HttpRequest, HttpResponse
from django.utils import timezone
from ninja import Header, NinjaAPI, Query, Router, Schema

from accounts.models import ROLE_ADMIN, ROLE_TECHNICIAN
from accounts.permissions import require_role
from commands.errors import CommandError, ErrorCode, ErrorEnvelope, InUseDetails, validation_error
from commands.http import register_command_error_handlers
from commands.service import CommandContext, register_command, run_command

from .models import Customer

api = NinjaAPI(urls_namespace="customers", docs_url=None, openapi_url=None)
register_command_error_handlers(api)
router = Router()

CUSTOMER_CREATE = register_command("customer.create")
CUSTOMER_UPDATE = register_command("customer.update")
CUSTOMER_DELETE = register_command("customer.delete")

MAX_LENGTH = 100
MAX_ADDRESS = 500
PAGE_SIZE = 25
_signed_in = require_role(ROLE_TECHNICIAN, ROLE_ADMIN)
_admin = require_role(ROLE_ADMIN)
_PHONE = re.compile(r"^\+?[0-9 \-]+$")


class CustomerIn(Schema):
    kind: Literal["person", "company"]
    name: str
    contact_person: str = ""
    phone: str
    email: str
    address: str = ""


class CustomerPatch(Schema):
    name: str
    contact_person: str = ""
    phone: str
    email: str
    address: str = ""


class CustomerOut(Schema):
    id: str
    kind: Literal["person", "company"]
    name: str
    contact_person: str
    phone: str
    email: str
    address: str
    created_at: str


class CustomerPage(Schema):
    items: list[CustomerOut]
    total: int
    page: int
    page_size: int


class CustomerEnvelope(Schema):
    ok: Literal[True]
    result: CustomerOut


class CustomerPageEnvelope(Schema):
    ok: Literal[True]
    result: CustomerPage


class ListQuery(Schema):
    q: str = ""
    page: int = 1
    size: int = PAGE_SIZE


def _out(c: Customer) -> CustomerOut:
    return CustomerOut(
        id=str(c.pk),
        kind=c.kind,
        name=c.name,
        contact_person=c.contact_person,
        phone=c.phone,
        email=c.email,
        address=c.address,
        created_at=c.created_at.isoformat(),
    )


def _text(raw: str, field: str, label: str, *, required: bool) -> str:
    value = raw.strip()
    if "\x00" in value:
        raise validation_error(f"{label} contains invalid characters", field)
    if not value:
        if required:
            raise validation_error(f"{label} is required", field)
        return ""
    if len(value) > MAX_LENGTH:
        raise validation_error(f"{label} must be at most {MAX_LENGTH} characters", field)
    return value


def _clean(kind: str, p: CustomerPatch | CustomerIn) -> dict[str, str]:
    company = kind == "company"
    name = _text(p.name, "name", "Company name" if company else "Name", required=True)
    contact = _text(p.contact_person, "contact_person", "Contact person", required=company)
    if not company:
        contact = ""
    phone = _text(p.phone, "phone", "Phone", required=True)
    if len(phone) > 40:
        raise validation_error("Phone is too long", "phone")
    digits = sum(ch.isdigit() for ch in phone)
    if not _PHONE.match(phone) or not 6 <= digits <= 20:
        raise validation_error("Phone must have 6 to 20 digits", "phone")
    email = _text(p.email, "email", "Email", required=True)
    try:
        validate_email(email)
    except ValidationError:
        raise validation_error("Enter a valid email address", "email") from None
    address = p.address.strip()
    if len(address) > MAX_ADDRESS or "\x00" in address:
        raise validation_error(f"Address must be at most {MAX_ADDRESS} characters", "address")
    return {
        "name": name,
        "contact_person": contact,
        "phone": phone,
        "email": email,
        "address": address,
    }


def _customer(customer_id: str, *, lock: bool = False) -> Customer:
    if not (customer_id.isascii() and customer_id.isdigit() and len(customer_id) <= 18):
        raise validation_error("Customer does not exist")
    qs = Customer.objects.select_for_update() if lock else Customer.objects
    customer = qs.filter(pk=int(customer_id)).first()
    if customer is None:
        raise validation_error("Customer does not exist")
    return customer  # type: ignore[no-any-return]


@router.get("/customers", response={200: CustomerPageEnvelope}, auth=_signed_in)
def list_customers(request: HttpRequest, params: Query[ListQuery]) -> dict[str, Any]:
    qs = Customer.objects.all()
    term = params.q.replace("\x00", "").strip()
    if term:
        qs = qs.filter(
            Q(name__icontains=term)
            | Q(contact_person__icontains=term)
            | Q(phone__icontains=term)
            | Q(email__icontains=term)
        )
    total = qs.count()
    size = min(max(params.size, 1), PAGE_SIZE)
    pages = max(1, -(-total // size))
    page = min(max(params.page, 1), pages)
    rows = qs.order_by("name", "id")[(page - 1) * size : page * size]
    return {
        "ok": True,
        "result": {
            "items": [_out(c) for c in rows],
            "total": total,
            "page": page,
            "page_size": size,
        },
    }


@router.get(
    "/customers/{customer_id}",
    response={200: CustomerEnvelope, 422: ErrorEnvelope},
    auth=_signed_in,
)
def get_customer(request: HttpRequest, customer_id: str) -> dict[str, Any]:
    if not (customer_id.isascii() and customer_id.isdigit() and len(customer_id) <= 18):
        raise Http404
    customer = Customer.objects.filter(pk=int(customer_id)).first()
    if customer is None:
        raise Http404
    return {"ok": True, "result": _out(customer)}


@router.post(
    "/customers",
    response={200: CustomerEnvelope, 403: ErrorEnvelope, 422: ErrorEnvelope},
    auth=_signed_in,
)
def create_customer(
    request: HttpRequest,
    payload: CustomerIn,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> HttpResponse:
    def handle(ctx: CommandContext) -> CustomerOut:
        fields = _clean(payload.kind, payload)
        with transaction.atomic():
            customer = Customer.objects.create(kind=payload.kind, **fields)
        # Audit carries the id and field names only: never a contact value.
        ctx.audit(
            target_type="customer",
            target_id=str(customer.pk),
            before=None,
            after={"kind": customer.kind, "fields": sorted(fields)},
        )
        return _out(customer)

    return run_command(request, CUSTOMER_CREATE, payload.model_dump(), idempotency_key, handle)


@router.patch(
    "/customers/{customer_id}",
    response={200: CustomerEnvelope, 403: ErrorEnvelope, 422: ErrorEnvelope},
    auth=_admin,
)
def update_customer(
    request: HttpRequest,
    customer_id: str,
    payload: CustomerPatch,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> HttpResponse:
    def handle(ctx: CommandContext) -> CustomerOut:
        customer = _customer(customer_id, lock=True)
        fields = _clean(customer.kind, payload)
        changed = sorted(k for k, v in fields.items() if getattr(customer, k) != v)
        for key, value in fields.items():
            setattr(customer, key, value)
        customer.updated_at = timezone.now()
        customer.save()
        ctx.audit(
            target_type="customer",
            target_id=str(customer.pk),
            before=None,
            after={"changed": changed},
        )
        return _out(customer)

    body: dict[str, Any] = {"id": customer_id, **payload.model_dump()}
    return run_command(request, CUSTOMER_UPDATE, body, idempotency_key, handle)


@router.delete(
    "/customers/{customer_id}",
    response={200: CustomerEnvelope, 403: ErrorEnvelope, 409: ErrorEnvelope, 422: ErrorEnvelope},
    auth=_admin,
)
def delete_customer(
    request: HttpRequest,
    customer_id: str,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> HttpResponse:
    def handle(ctx: CommandContext) -> CustomerOut:
        customer = _customer(customer_id, lock=True)
        # Reverse relation from the claims app; its default manager hides deleted claims.
        count: int = customer.claims.count()
        if count:
            raise CommandError(
                ErrorCode.IN_USE,
                f"In use by {count} claims. Archive or reassign first.",
                InUseDetails(count=count, things="claims"),
            )
        out = _out(customer)
        customer.deleted_at = timezone.now()
        customer.save(update_fields=["deleted_at"])
        ctx.audit(
            target_type="customer", target_id=str(customer.pk), before=None, after={"deleted": True}
        )
        return out

    return run_command(request, CUSTOMER_DELETE, {"id": customer_id}, idempotency_key, handle)


api.add_router("", router)
