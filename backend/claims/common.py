"""Shapes and helpers shared by the claim and photo endpoints."""

from typing import Literal

from django.db.models import OuterRef, QuerySet, Subquery
from ninja import Schema

from .models import Claim, ClaimPhoto, Decision


class PhotoOut(Schema):
    id: str
    name: str
    size: int
    content_type: str


class NamedRef(Schema):
    id: str
    name: str


class ClaimOut(Schema):
    id: str
    claim_id: str
    status: str
    brand: NamedRef
    battery_type: NamedRef
    serial_number: str
    purchase_date: str
    as_of_date: str
    policy_version_id: str
    customer: NamedRef
    photo: PhotoOut | None
    outcome: Literal["replace", "repair", "reject", "awaiting_review"] | None = None
    created_at: str


class ClaimEnvelope(Schema):
    ok: Literal[True]
    result: ClaimOut


def photo_out(p: ClaimPhoto) -> PhotoOut:
    return PhotoOut(id=str(p.pk), name=p.display_name, size=p.size, content_type=p.content_type)


def live_photo(claim: Claim) -> ClaimPhoto | None:
    photo: ClaimPhoto | None = claim.photos.filter(detached_at__isnull=True).first()
    return photo


def outcome_of(c: Claim) -> str | None:
    if c.status == "awaiting_admin_decision":
        return "awaiting_review"
    decision = Decision.objects.filter(claim=c).first()
    return decision.outcome if decision else None


def out(c: Claim) -> ClaimOut:
    return ClaimOut(
        id=str(c.pk),
        claim_id=str(c.claim_id),
        status=c.status,
        brand=NamedRef(id=str(c.brand_id), name=c.brand.name),
        battery_type=NamedRef(id=str(c.battery_type_id), name=c.battery_type.name),
        serial_number=c.serial_number,
        purchase_date=c.purchase_date.isoformat(),
        as_of_date=c.as_of_date.isoformat(),
        policy_version_id=str(c.policy_version_id),
        customer=NamedRef(id=str(c.customer_id), name=c.customer.name),
        photo=photo_out(photo) if (photo := live_photo(c)) else None,
        outcome=outcome_of(c),  # type: ignore[arg-type]
        created_at=c.created_at.isoformat(),
    )


def pk(raw: str) -> int | None:
    return int(raw) if raw.isascii() and raw.isdigit() and len(raw) <= 18 else None


class ClaimRow(Schema):
    id: str
    claim_id: str
    status: str
    brand: NamedRef
    battery_type: NamedRef
    serial_number: str
    customer: NamedRef
    technician: NamedRef
    outcome: Literal["replace", "repair", "reject", "awaiting_review"] | None = None
    waiting_since: str | None = None  # when it began awaiting an Admin
    created_at: str


class ClaimPage(Schema):
    items: list[ClaimRow]
    total: int
    page: int
    page_size: int


class ClaimPageEnvelope(Schema):
    ok: Literal[True]
    result: ClaimPage


def listed(qs: QuerySet[Claim]) -> QuerySet[Claim]:
    """What a list row needs in a fixed number of queries (names and the Decision outcome)."""
    return qs.select_related("brand", "battery_type", "customer", "owner").annotate(
        decision_outcome=Subquery(
            Decision.objects.filter(claim=OuterRef("pk")).values("outcome")[:1]
        )
    )


def row(c: Claim) -> ClaimRow:
    outcome = (
        "awaiting_review"
        if c.status == "awaiting_admin_decision"
        else getattr(c, "decision_outcome", None)
    )
    return ClaimRow(
        id=str(c.pk),
        claim_id=c.claim_id,
        status=c.status,
        brand=NamedRef(id=str(c.brand_id), name=c.brand.name),
        battery_type=NamedRef(id=str(c.battery_type_id), name=c.battery_type.name),
        serial_number=c.serial_number,
        customer=NamedRef(id=str(c.customer_id), name=c.customer.name),
        technician=NamedRef(id=str(c.owner_id), name=c.owner.username),
        outcome=outcome,  # type: ignore[arg-type]
        waiting_since=c.escalated_at.isoformat() if c.escalated_at else None,
        created_at=c.created_at.isoformat(),
    )
