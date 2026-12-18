"""Claim lists with status beside outcome, and the Admin's All claims (Story 7.1)."""

import pytest
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from claims.models import Claim, Decision
from customers.models import Customer
from tests.test_answers import _setup
from tests.test_approve import ctx  # noqa: F401
from tests.test_claim_list import _active_pair, _mine
from tests.test_claims import _admit, _body, _tech, customer  # noqa: F401
from tests.test_clauses import _storage, admin  # noqa: F401
from tests.test_rules_authoring import Ctx
from tests.test_submit import _finish, _submit

pytestmark = pytest.mark.django_db
# ruff: noqa: F811


def test_rows_carry_the_outcome_and_the_technician(ctx: Ctx, customer: Customer) -> None:
    tech, inspection = _setup(ctx, customer)
    decided = Claim.objects.get()
    assert _submit(tech, inspection, _finish(tech, inspection)).status_code == 200
    brand, kind = _active_pair()
    waiting = _admit(tech, _body(brand, kind, customer, serial_number="W"), "w").json()["result"]
    Claim.objects.filter(pk=waiting["id"]).update(status="awaiting_admin_decision")
    fresh = _admit(tech, _body(brand, kind, customer, serial_number="F"), "f").json()["result"]
    rows = {r["id"]: r for r in tech.get("/api/claims").json()["result"]["items"]}
    assert (
        rows[str(decided.pk)]["outcome"] == "reject"
        and rows[str(decided.pk)]["status"] == "decided"
    )
    assert rows[waiting["id"]]["outcome"] == "awaiting_review"
    assert rows[waiting["id"]]["status"] == "awaiting_admin_decision"
    assert rows[fresh["id"]]["outcome"] is None
    assert rows[fresh["id"]]["technician"]["name"] == "t1"


def test_all_claims_is_admin_only_and_shows_every_technician(
    ctx: Ctx, customer: Customer, admin: Client
) -> None:
    mine = _mine(ctx, customer, _tech("t1"), 2)
    brand, kind = _active_pair()
    theirs = _admit(_tech("t2"), _body(brand, kind, customer, serial_number="T2"), "t2").json()[
        "result"
    ]["id"]
    result = admin.get("/api/claims/all").json()["result"]
    assert result["total"] == 3 and result["page_size"] == 25
    assert [r["id"] for r in result["items"]] == [theirs, mine[1], mine[0]]
    assert {r["technician"]["name"] for r in result["items"]} == {"t1", "t2"}
    assert [r["id"] for r in admin.get("/api/claims/all?q=t2").json()["result"]["items"]] == [
        theirs
    ]
    assert admin.get("/api/claims/all?q=SN-1").json()["result"]["total"] == 1


def test_a_technician_or_anonymous_caller_gets_no_all_claims(ctx: Ctx, customer: Customer) -> None:
    tech = _tech("t1")
    _mine(ctx, customer, tech)
    response = tech.get("/api/claims/all")
    assert response.status_code == 403 and response.json()["error"]["code"] == "ForbiddenPrincipal"
    assert Client().get("/api/claims/all").status_code == 401


def test_deleted_claims_never_appear_in_either_list(
    ctx: Ctx, customer: Customer, admin: Client
) -> None:
    tech = _tech("t1")
    ids = _mine(ctx, customer, tech, 2)
    Claim.all_objects.filter(pk=ids[0]).update(deleted_at=timezone.now())
    assert [r["id"] for r in tech.get("/api/claims").json()["result"]["items"]] == [ids[1]]
    assert [r["id"] for r in admin.get("/api/claims/all").json()["result"]["items"]] == [ids[1]]


def test_a_technician_search_never_matches_the_technician_name(
    ctx: Ctx, customer: Customer, admin: Client
) -> None:
    tech = _tech("zebra")
    _mine(ctx, customer, tech)
    assert tech.get("/api/claims?q=zebra").json()["result"]["total"] == 0
    assert admin.get("/api/claims/all?q=zebra").json()["result"]["total"] == 1


def test_a_page_costs_the_same_number_of_queries_whatever_its_size(
    ctx: Ctx, customer: Customer, admin: Client
) -> None:
    tech = _tech("t1")
    ids = _mine(ctx, customer, tech, 25)
    Decision  # noqa: B018 - the annotation reads decisions in the same query
    counts = []
    for size in (1, 25):
        with CaptureQueriesContext(connection) as small:
            assert len(tech.get(f"/api/claims?size={size}").json()["result"]["items"]) == size
        with CaptureQueriesContext(connection) as large:
            assert len(admin.get(f"/api/claims/all?size={size}").json()["result"]["items"]) == size
        counts.append((len(small), len(large)))
    assert counts[0] == counts[1], counts
    assert len(ids) == 25
