from typing import Any

import pytest
from django.test import Client

from claims.models import Claim, ClaimPhoto
from commands.models import AuditEntry
from customers.models import Customer
from tests.test_approve import ctx  # noqa: F401
from tests.test_claims import _active, _admit, _body, _tech, customer  # noqa: F401
from tests.test_clauses import _storage, admin  # noqa: F401
from tests.test_rules_authoring import Ctx

pytestmark = pytest.mark.django_db
# ruff: noqa: F811


def _delete(client: Client, claim_id: str, key: str = "d1") -> Any:
    return client.delete(f"/api/claims/{claim_id}", headers={"Idempotency-Key": key})


def _mine(ctx: Ctx, customer: Customer, tech: Client, n: int = 1) -> list[str]:
    brand, kind = _active(ctx)
    ids = []
    for i in range(n):
        res = _admit(tech, _body(brand, kind, customer, serial_number=f"SN-{i}"), f"k{i}")
        ids.append(res.json()["result"]["id"])
    return ids


def test_list_is_own_newest_first_and_paged(ctx: Ctx, customer: Customer) -> None:
    tech = _tech("t1")
    ids = _mine(ctx, customer, tech, 27)
    other = _admit(
        _tech("t2"),
        _body(*_active_pair(), customer, serial_number="THEIRS"),
        "z",
    ).json()["result"]["id"]
    first = tech.get("/api/claims").json()["result"]
    assert first["total"] == 27 and first["page_size"] == 25 and len(first["items"]) == 25
    assert first["items"][0]["id"] == ids[-1] and other not in {r["id"] for r in first["items"]}
    second = tech.get("/api/claims?page=2").json()["result"]
    assert [r["id"] for r in second["items"]] == [ids[1], ids[0]]
    assert tech.get("/api/claims?size=1000").json()["result"]["page_size"] == 25


def _active_pair() -> tuple[Any, Any]:
    from catalog.models import BatteryType, Brand

    return Brand.objects.get(), BatteryType.objects.get()


def test_search_matches_id_serial_customer_brand_type_but_not_contact(
    ctx: Ctx, customer: Customer
) -> None:
    tech = _tech("t1")
    _mine(ctx, customer, tech, 2)
    brand, kind = _active_pair()

    def count(q: str) -> int:
        return int(tech.get("/api/claims", {"q": q}).json()["result"]["total"])

    claim = Claim.objects.first()
    assert claim is not None
    for term in (claim.claim_id.lower(), "sn-1", "sam sec", brand.name.upper(), kind.name[:3]):
        assert count(term) >= 1, term
    for term in ("secret.person@example.com", "7700", "Hidden Lane", "nothing-matches"):
        assert count(term) == 0, term


def test_other_roles_and_anonymous_cannot_list(ctx: Ctx) -> None:
    assert ctx.client.get("/api/claims").status_code == 403
    assert Client().get("/api/claims").status_code == 401
    assert ctx.client.delete("/api/claims/1", headers={"Idempotency-Key": "x"}).status_code == 403


def test_delete_soft_deletes_audits_and_hides_everywhere(
    ctx: Ctx, customer: Customer, _storage: None
) -> None:
    tech = _tech("t1")
    (cid,) = _mine(ctx, customer, tech)
    brand, _ = _active_pair()
    assert (
        tech.get("/api/claims/serial-count", {"brand_id": str(brand.pk), "serial": "SN-0"}).json()[
            "result"
        ]["count"]
        == 1
    )
    res = _delete(tech, cid)
    assert res.status_code == 200, res.content
    claim = Claim.all_objects.get(pk=cid)
    assert claim.deleted_at is not None and Claim.objects.count() == 0
    entry = AuditEntry.objects.get(command="claim.delete")
    assert entry.target_id == cid and "Sam" not in str(entry.after) and entry.principal_id != ""
    assert tech.get("/api/claims").json()["result"]["total"] == 0
    assert tech.get(f"/api/claims/{cid}").status_code == 404
    assert (
        tech.get("/api/claims/serial-count", {"brand_id": str(brand.pk), "serial": "SN-0"}).json()[
            "result"
        ]["count"]
        == 0
    )
    assert tech.get("/api/claims", {"q": "SN-0"}).json()["result"]["total"] == 0
    photo = tech.post(
        f"/api/claims/{cid}/photo",
        {"photo_id": "1"},
        content_type="application/json",
        headers={"Idempotency-Key": "p"},
    )
    assert photo.status_code == 422
    assert _delete(tech, cid, "d2").status_code == 422
    assert ClaimPhoto.objects.count() == 0


def test_delete_replay_one_audit_row(ctx: Ctx, customer: Customer) -> None:
    tech = _tech("t1")
    (cid,) = _mine(ctx, customer, tech)
    assert _delete(tech, cid, "same").json() == _delete(tech, cid, "same").json()
    assert AuditEntry.objects.filter(command="claim.delete").count() == 1


@pytest.mark.parametrize("status", ["awaiting_admin_decision", "decided"])
def test_locked_claims_cannot_be_deleted(ctx: Ctx, customer: Customer, status: str) -> None:
    tech = _tech("t1")
    (cid,) = _mine(ctx, customer, tech)
    Claim.objects.filter(pk=cid).update(status=status)
    res = _delete(tech, cid)
    assert res.status_code == 422 and "cannot be deleted" in res.json()["error"]["message"]
    assert Claim.all_objects.get(pk=cid).deleted_at is None


def test_non_owner_cannot_delete_or_open(ctx: Ctx, customer: Customer) -> None:
    (cid,) = _mine(ctx, customer, _tech("t1"))
    other = _tech("t2")
    assert _delete(other, cid).status_code == 403
    assert other.get(f"/api/claims/{cid}").status_code == 403
    assert other.get("/api/claims").json()["result"]["total"] == 0
    assert Claim.objects.get(pk=cid).deleted_at is None


def test_search_cannot_reach_other_technicians_and_survives_nul(
    ctx: Ctx, customer: Customer
) -> None:
    mine, theirs = _tech("t1"), _tech("t2")
    brand, kind = _active(ctx)
    _admit(theirs, _body(brand, kind, customer, serial_number="THEIR-SERIAL"), "x")
    their_id = Claim.objects.get().claim_id
    for term in ("THEIR-SERIAL", their_id, "sam secret"):
        assert mine.get("/api/claims", {"q": term}).json()["result"]["total"] == 0
    assert mine.get("/api/claims", {"q": "\x00"}).status_code == 200
    assert (
        mine.get(
            "/api/claims/serial-count", {"brand_id": str(brand.pk), "serial": "\x00"}
        ).status_code
        == 200
    )
