from typing import Any

import pytest
from django.test import Client
from django.utils import timezone

from claims.models import Claim
from commands.models import AuditEntry
from customers.models import Customer
from tests.test_approve import ctx  # noqa: F401
from tests.test_claims import _active, _admit, _body, _tech, customer  # noqa: F401
from tests.test_clauses import admin  # noqa: F401
from tests.test_rules_authoring import Ctx

pytestmark = pytest.mark.django_db
# ruff: noqa: F811


def _del(client: Client, customer_id: Any, key: str = "d1") -> Any:
    return client.delete(f"/api/customers/{customer_id}", headers={"Idempotency-Key": key})


def _history(client: Client, customer_id: Any, page: int = 1) -> Any:
    return client.get("/api/claims/by-customer", {"customer_id": str(customer_id), "page": page})


def test_history_is_own_for_technicians_and_all_for_admins(ctx: Ctx, customer: Customer) -> None:
    brand, kind = _active(ctx)
    mine, theirs = _tech("t1"), _tech("t2")
    a = _admit(mine, _body(brand, kind, customer), "a").json()["result"]["id"]
    b = _admit(theirs, _body(brand, kind, customer, serial_number="X"), "b").json()["result"]["id"]
    own = _history(mine, customer.pk).json()["result"]
    assert [r["id"] for r in own["items"]] == [a] and own["total"] == 1
    everyone = _history(ctx.client, customer.pk).json()["result"]
    assert [r["id"] for r in everyone["items"]] == [b, a] and everyone["total"] == 2
    Claim.objects.filter(pk=a).update(deleted_at=timezone.now())
    assert _history(ctx.client, customer.pk).json()["result"]["total"] == 1
    assert _history(mine, customer.pk).json()["result"]["total"] == 0
    assert _history(Client(), customer.pk).status_code == 401


def test_history_is_paged_at_25(ctx: Ctx, customer: Customer) -> None:
    brand, kind = _active(ctx)
    tech = _tech("t1")
    for i in range(26):
        _admit(tech, _body(brand, kind, customer, serial_number=f"S{i}"), f"k{i}")
    first = _history(tech, customer.pk).json()["result"]
    assert len(first["items"]) == 25 and first["total"] == 26
    assert len(_history(tech, customer.pk, 2).json()["result"]["items"]) == 1


def test_delete_blocked_by_active_claim_but_not_by_deleted_or_none(
    ctx: Ctx, customer: Customer
) -> None:
    brand, kind = _active(ctx)
    tech = _tech("t1")
    claim_id = _admit(tech, _body(brand, kind, customer), "a").json()["result"]["id"]
    blocked = _del(ctx.client, customer.pk)
    assert blocked.status_code == 409
    error = blocked.json()["error"]
    assert error["code"] == "InUse" and error["details"]["count"] == 1
    assert "In use by 1 claims. Archive or reassign first." in error["message"]
    assert Customer.objects.filter(pk=customer.pk).exists()
    Claim.objects.filter(pk=claim_id).update(deleted_at=timezone.now())
    assert _del(ctx.client, customer.pk, "d2").status_code == 200
    empty = Customer.objects.create(kind="person", name="Nobody", phone="1", email="n@x.co")
    assert _del(ctx.client, empty.pk, "d3").status_code == 200


def test_delete_hides_the_customer_everywhere_and_audits_without_contact(
    ctx: Ctx, customer: Customer
) -> None:
    assert _del(ctx.client, customer.pk).status_code == 200
    assert Customer.all_objects.get(pk=customer.pk).deleted_at is not None
    entry = AuditEntry.objects.get(command="customer.delete")
    dump = f"{entry.before} {entry.after} {entry.target_id}"
    assert entry.target_id == str(customer.pk)
    for secret in ("Sam", "Secret", "secret.person", "7700", "Hidden"):
        assert secret not in dump
    assert ctx.client.get("/api/customers", {"q": "Sam"}).json()["result"]["total"] == 0
    assert ctx.client.get(f"/api/customers/{customer.pk}").status_code == 404
    assert _del(ctx.client, customer.pk, "d2").status_code == 422


def test_delete_replay_and_roles(ctx: Ctx, customer: Customer) -> None:
    assert _del(_tech("t1"), customer.pk).status_code == 403
    assert _del(Client(), customer.pk).status_code == 401
    assert Customer.objects.filter(pk=customer.pk).exists()
    assert (
        _del(ctx.client, customer.pk, "same").json() == _del(ctx.client, customer.pk, "same").json()
    )
    assert AuditEntry.objects.filter(command="customer.delete").count() == 1


def test_claim_cannot_be_admitted_for_a_deleted_customer(ctx: Ctx, customer: Customer) -> None:
    brand, kind = _active(ctx)
    _del(ctx.client, customer.pk)
    assert _admit(_tech("t1"), _body(brand, kind, customer)).status_code == 422


def test_deleted_customer_is_absent_from_the_unfiltered_list(ctx: Ctx, customer: Customer) -> None:
    other = Customer.objects.create(kind="person", name="Other", phone="123456", email="o@x.co")
    _del(ctx.client, customer.pk)
    names = [c["name"] for c in ctx.client.get("/api/customers").json()["result"]["items"]]
    assert names == [other.name]


def test_customer_list_size_is_honoured_and_capped(ctx: Ctx) -> None:
    for i in range(30):
        Customer.objects.create(kind="person", name=f"C{i:02}", phone="123456", email="c@x.co")
    assert len(ctx.client.get("/api/customers", {"size": 10}).json()["result"]["items"]) == 10
    assert len(ctx.client.get("/api/customers", {"size": 1000}).json()["result"]["items"]) == 25
    assert ctx.client.get("/api/customers", {"q": "\x00"}).status_code == 200


def test_overlong_phone_is_a_validation_error(ctx: Ctx) -> None:
    body = {"kind": "person", "name": "A", "phone": "1-2-3-4-5-6" + "-" * 45, "email": "a@x.co"}
    res = ctx.client.post(
        "/api/customers", body, content_type="application/json", headers={"Idempotency-Key": "p"}
    )
    assert res.status_code == 422
