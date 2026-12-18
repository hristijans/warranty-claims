import datetime
import threading
from typing import Any

import pytest
from django.db import connections
from django.test import Client
from django.utils import timezone

from accounts.models import ROLE_TECHNICIAN, User
from claims.api import shop_today
from claims.models import Claim
from commands.models import AuditEntry, IdempotencyRecord
from customers.models import Customer
from policies.models import PolicyCoverage, PolicyVersion, VersionStatus
from tests.test_approval_check import _ready
from tests.test_approve import _approve, _clone, ctx  # noqa: F401
from tests.test_clauses import _storage, admin, technician  # noqa: F401
from tests.test_rules_authoring import Ctx

pytestmark = pytest.mark.django_db
# ruff: noqa: F811

EMAIL = "secret.person@example.com"
PHONE = "+44 7700 900999"


def _tech(name: str) -> Client:
    user = User.objects.create_user(username=name, password="x", role=ROLE_TECHNICIAN)
    client = Client()
    client.force_login(user)
    return client


@pytest.fixture
def customer() -> Customer:
    made: Customer = Customer.objects.create(
        kind="person", name="Sam Secret", phone=PHONE, email=EMAIL, address="9 Hidden Lane"
    )
    return made


def _active(ctx: Ctx) -> tuple[Any, Any]:
    """Approve the ctx policy so its pair is covered; returns (brand, battery type)."""
    _ready(ctx)
    assert _approve(ctx.client, ctx.base).status_code == 200
    upload = ctx.upload
    return upload.brand, upload.battery_types.get()


def _body(brand: Any, kind: Any, customer: Customer, **over: Any) -> dict[str, Any]:
    body = {
        "brand_id": str(brand.pk),
        "battery_type_id": str(kind.pk),
        "serial_number": "SN-1",
        "purchase_date": "2025-01-31",
        "customer_id": str(customer.pk),
    }
    return body | over


def _admit(client: Client, body: dict[str, Any], key: str = "k1") -> Any:
    return client.post(
        "/api/claims", body, content_type="application/json", headers={"Idempotency-Key": key}
    )


def test_anonymous_and_admin_cannot_admit_or_read(ctx: Ctx, customer: Customer) -> None:
    brand, kind = _active(ctx)
    body = _body(brand, kind, customer)
    assert _admit(Client(), body).status_code == 401
    assert Client().get("/api/claims/1").status_code == 401
    assert _admit(ctx.client, body).status_code == 403
    assert Claim.objects.count() == 0
    mine = _admit(_tech("t1"), body).json()["result"]["id"]
    assert ctx.client.get(f"/api/claims/{mine}").status_code == 200  # Admin reads (Story 7.3)


def test_admit_pins_the_active_version_and_records_today(ctx: Ctx, customer: Customer) -> None:
    brand, kind = _active(ctx)
    response = _admit(_tech("t1"), _body(brand, kind, customer, serial_number="  SN-1  "))
    assert response.status_code == 200, response.content
    result = response.json()["result"]
    claim = Claim.objects.get()
    assert result["claim_id"] == f"CL-{claim.pk:06d}" and result["status"] == "opened"
    assert claim.policy_version_id == PolicyCoverage.objects.get().version_id
    assert claim.as_of_date == shop_today() and claim.serial_number == "SN-1"
    assert result["customer"]["name"] == "Sam Secret"
    assert result["brand"]["name"] == brand.name and result["battery_type"]["name"] == kind.name


def test_audit_has_ids_and_no_contact_values(ctx: Ctx, customer: Customer) -> None:
    brand, kind = _active(ctx)
    _admit(_tech("t1"), _body(brand, kind, customer))
    entry = AuditEntry.objects.get(command="claim.admit")
    assert entry.after["customer_id"] == str(customer.pk)
    assert entry.after["policy_version_id"] == str(Claim.objects.get().policy_version_id)
    dump = f"{entry.before} {entry.after} {entry.target_id}"
    for secret in ("Sam", "Secret", EMAIL, "7700", "Hidden"):
        assert secret not in dump


def test_replay_creates_one_claim_and_one_audit_row(ctx: Ctx, customer: Customer) -> None:
    brand, kind = _active(ctx)
    tech = _tech("t1")
    first = _admit(tech, _body(brand, kind, customer), "same")
    second = _admit(tech, _body(brand, kind, customer), "same")
    assert first.json() == second.json()
    assert Claim.objects.count() == 1
    assert AuditEntry.objects.filter(command="claim.admit").count() == 1
    assert IdempotencyRecord.objects.filter(command="claim.admit").count() == 1


@pytest.mark.parametrize(
    ("over", "field"),
    [
        ({"serial_number": "   "}, "serial_number"),
        ({"serial_number": "x" * 101}, "serial_number"),
        ({"purchase_date": "not a date"}, "purchase_date"),
        ({"purchase_date": "2999-01-01"}, "purchase_date"),
        ({"customer_id": "999999"}, "customer_id"),
        ({"customer_id": "abc"}, "customer_id"),
        ({"brand_id": "999999"}, "battery_type_id"),
        ({"battery_type_id": "999999"}, "battery_type_id"),
    ],
)
def test_validation(ctx: Ctx, customer: Customer, over: dict[str, str], field: str) -> None:
    brand, kind = _active(ctx)
    response = _admit(_tech("t1"), _body(brand, kind, customer, **over))
    assert response.status_code == 422
    assert response.json()["error"]["details"][0]["field"] == field
    assert Claim.objects.count() == 0


def test_purchase_date_today_is_allowed_and_tomorrow_is_not(ctx: Ctx, customer: Customer) -> None:
    brand, kind = _active(ctx)
    tech = _tech("t1")
    today = shop_today()
    ok = _admit(tech, _body(brand, kind, customer, purchase_date=today.isoformat()), "a")
    late = _admit(
        tech,
        _body(
            brand, kind, customer, purchase_date=(today + datetime.timedelta(days=1)).isoformat()
        ),
        "b",
    )
    assert (ok.status_code, late.status_code) == (200, 422)


def test_pair_with_no_active_policy_is_refused_by_name(ctx: Ctx, customer: Customer) -> None:
    _ready(ctx)  # reviewed but not approved
    upload = ctx.upload
    response = _admit(_tech("t1"), _body(upload.brand, upload.battery_types.get(), customer))
    assert response.status_code == 422
    message = response.json()["error"]["message"]
    assert message.startswith("No active policy for") and "Ask an admin to approve one." in message
    assert (
        Claim.objects.count() == 0 and AuditEntry.objects.filter(command="claim.admit").count() == 0
    )


def test_a_type_of_another_brand_is_not_set_up(ctx: Ctx, customer: Customer) -> None:
    from catalog.models import BatteryType, Brand

    brand, kind = _active(ctx)
    other = Brand.objects.create(name="Other")
    response = _admit(_tech("t1"), _body(other, kind, customer))
    assert "not set up" in response.json()["error"]["message"]
    assert BatteryType.objects.filter(brand=other).count() == 0


def test_a_newer_approval_never_moves_an_existing_claim(ctx: Ctx, customer: Customer) -> None:
    brand, kind = _active(ctx)
    old = PolicyVersion.objects.get(upload=ctx.upload)
    _admit(_tech("t1"), _body(brand, kind, customer))
    other = _clone(ctx)
    assert _approve(ctx.client, other, key="b1").status_code == 200
    old.refresh_from_db()
    assert old.status == VersionStatus.ARCHIVED
    claim = Claim.objects.get()
    assert claim.policy_version_id == old.pk
    assert PolicyCoverage.objects.get().version_id != old.pk
    later = _admit(_tech("t2"), _body(brand, kind, customer), "k2").json()["result"]
    assert later["policy_version_id"] == str(PolicyCoverage.objects.get().version_id)


def test_serial_count_is_case_insensitive_trimmed_per_brand_and_counts_live_claims(
    ctx: Ctx, customer: Customer
) -> None:
    brand, kind = _active(ctx)
    tech = _tech("t1")
    other = _tech("t2")
    _admit(tech, _body(brand, kind, customer, serial_number="Ab-12"), "a")
    _admit(other, _body(brand, kind, customer, serial_number="ab-12"), "b")
    gone = _admit(other, _body(brand, kind, customer, serial_number="AB-12"), "c").json()["result"]
    Claim.objects.filter(pk=gone["id"]).update(deleted_at=timezone.now())

    def count(client: Client, serial: str, brand_id: Any = brand.pk) -> Any:
        return client.get("/api/claims/serial-count", {"brand_id": brand_id, "serial": serial})

    result = count(tech, "  AB-12 ").json()["result"]
    assert result == {"count": 2}
    assert count(tech, "other").json()["result"] == {"count": 0}
    assert count(tech, "AB-12", 999999).json()["result"] == {"count": 0}
    assert count(Client(), "AB-12").status_code == 401
    assert count(ctx.client, "AB-12").status_code == 403


def test_only_the_owner_reads_a_claim(ctx: Ctx, customer: Customer) -> None:
    brand, kind = _active(ctx)
    owner, stranger = _tech("t1"), _tech("t2")
    cid = _admit(owner, _body(brand, kind, customer)).json()["result"]["id"]
    assert owner.get(f"/api/claims/{cid}").json()["result"]["serial_number"] == "SN-1"
    denied = stranger.get(f"/api/claims/{cid}")
    assert denied.status_code == 403 and denied.json()["error"]["code"] == "ForbiddenPrincipal"
    assert owner.get("/api/claims/999999").status_code == 404
    Claim.objects.filter(pk=cid).update(deleted_at=timezone.now())
    assert owner.get(f"/api/claims/{cid}").status_code == 404


@pytest.mark.django_db(transaction=True)
def test_admission_racing_an_approval_is_pinned_to_old_or_new_never_neither(
    ctx: Ctx, customer: Customer
) -> None:
    brand, kind = _active(ctx)
    old = PolicyVersion.objects.get(upload=ctx.upload)
    other = _clone(ctx)
    new_upload = int(other.rsplit("/", 1)[1])
    barrier = threading.Barrier(2)
    results: dict[str, Any] = {}
    admin_user = ctx.upload.uploaded_by
    tech_user = User.objects.create_user(username="racer", password="x", role=ROLE_TECHNICIAN)
    body = _body(brand, kind, customer)

    def admit() -> None:
        try:
            client = Client()
            client.force_login(tech_user)
            barrier.wait()
            results["admit"] = _admit(client, body, "race")
        finally:
            connections.close_all()

    def approve() -> None:
        try:
            client = Client()
            client.force_login(admin_user)
            check = client.get(f"{other}/approval-check").json()["result"]
            payload = {
                "expected_status": "draft",
                "rule_set_hash": check["rule_set_hash"],
                "coverage_token": check["coverage_token"],
            }
            barrier.wait()
            results["approve"] = _approve(client, other, payload, "race-approve")
        finally:
            connections.close_all()

    threads = [threading.Thread(target=admit), threading.Thread(target=approve)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert results["approve"].status_code == 200, results["approve"].content
    assert results["admit"].status_code == 200, results["admit"].content
    claim = Claim.objects.get()
    new = PolicyVersion.objects.get(upload_id=new_upload)
    assert claim.policy_version_id in {old.pk, new.pk}
    assert PolicyCoverage.objects.get().version_id == new.pk


def test_policy_check_reports_whether_the_pair_is_covered(ctx: Ctx) -> None:
    _ready(ctx)
    upload = ctx.upload
    tech = _tech("t1")
    query = {"brand_id": upload.brand.pk, "battery_type_id": upload.battery_types.get().pk}
    assert tech.get("/api/claims/policy-check", query).json()["result"] == {"covered": False}
    assert _approve(ctx.client, ctx.base).status_code == 200
    assert tech.get("/api/claims/policy-check", query).json()["result"] == {"covered": True}
    assert Client().get("/api/claims/policy-check", query).status_code == 401
    assert ctx.client.get("/api/claims/policy-check", query).status_code == 403
