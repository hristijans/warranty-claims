from typing import Any

import pytest
from django.test import Client

from accounts.models import ROLE_TECHNICIAN, User
from claims.models import Claim, ClaimStatus, Inspection
from commands.models import AuditEntry, IdempotencyRecord
from customers.models import Customer
from policies.models import PolicyVersion
from tests.test_approve import ctx  # noqa: F401
from tests.test_claims import _active, _admit, _body, _tech, customer  # noqa: F401
from tests.test_clauses import admin  # noqa: F401
from tests.test_rules_authoring import Ctx

pytestmark = pytest.mark.django_db
# ruff: noqa: F811


def _claim(ctx: Ctx, customer: Customer, tech: Client) -> str:
    brand, kind = _active(ctx)
    return str(_admit(tech, _body(brand, kind, customer)).json()["result"]["id"])


def _start(client: Client, claim: str, key: str = "s1", mode: str = "form") -> Any:
    return client.post(
        f"/api/claims/{claim}/inspections",
        {"mode": mode},
        content_type="application/json",
        headers={"Idempotency-Key": key},
    )


def test_start_creates_attempt_one_and_moves_the_claim(ctx: Ctx, customer: Customer) -> None:
    tech = _tech("t1")
    claim = _claim(ctx, customer, tech)
    response = _start(tech, claim)
    assert response.status_code == 200, response.content
    result = response.json()["result"]
    assert (result["label"], result["mode"], result["answered"]) == ("Attempt 1", "form", 0)
    inspection = Inspection.objects.get()
    assert (inspection.answer_seq, inspection.deleted_at) == (0, None)
    assert Claim.objects.get().status == ClaimStatus.GATHERING_EVIDENCE
    entry = AuditEntry.objects.get(command="inspection.start")
    assert entry.after["number"] == 1


def test_a_second_start_adds_attempt_two_and_keeps_the_status(ctx: Ctx, customer: Customer) -> None:
    tech = _tech("t1")
    claim = _claim(ctx, customer, tech)
    _start(tech, claim, "a")
    second = _start(tech, claim, "b").json()["result"]
    assert second["label"] == "Attempt 2"
    assert Claim.objects.get().status == ClaimStatus.GATHERING_EVIDENCE
    items = tech.get(f"/api/claims/{claim}/inspections").json()["result"]["items"]
    assert [i["label"] for i in items] == ["Attempt 1", "Attempt 2"]


def test_replay_creates_one_attempt_and_one_audit_row(ctx: Ctx, customer: Customer) -> None:
    tech = _tech("t1")
    claim = _claim(ctx, customer, tech)
    first = _start(tech, claim, "same")
    second = _start(tech, claim, "same")
    assert first.json() == second.json()
    assert Inspection.objects.count() == 1
    assert AuditEntry.objects.filter(command="inspection.start").count() == 1
    assert IdempotencyRecord.objects.filter(command="inspection.start").count() == 1


def test_other_technician_and_admin_cannot_start_or_list(ctx: Ctx, customer: Customer) -> None:
    owner = _tech("t1")
    claim = _claim(ctx, customer, owner)
    for client in (_tech("t2"), ctx.client):
        assert _start(client, claim).status_code == 403
    assert _tech("t3").get(f"/api/claims/{claim}/inspections").status_code == 403
    assert ctx.client.get(f"/api/claims/{claim}/inspections").status_code == 200  # Admin reads
    assert _start(Client(), claim).status_code == 401
    assert Inspection.objects.count() == 0
    assert owner.get("/api/claims/999999/inspections").status_code == 404


def test_chat_can_be_started_and_the_mode_is_audited(ctx: Ctx, customer: Customer) -> None:
    tech = _tech("t1")
    claim = _claim(ctx, customer, tech)
    response = _start(tech, claim, mode="chat")
    assert response.status_code == 200, response.content
    assert response.json()["result"]["mode"] == "chat"
    assert Inspection.objects.get().mode == "chat"
    assert AuditEntry.objects.get(command="inspection.start").after["mode"] == "chat"
    bad = _start(tech, claim, "s2", mode="voice")
    assert bad.status_code == 422 and Inspection.objects.count() == 1


def test_a_claim_awaiting_a_decision_cannot_start(ctx: Ctx, customer: Customer) -> None:
    tech = _tech("t1")
    claim = _claim(ctx, customer, tech)
    Claim.objects.filter(pk=claim).update(status="awaiting_admin_decision")
    assert _start(tech, claim).status_code == 422
    assert Inspection.objects.count() == 0


def test_an_unusable_rule_set_fails_with_validation_and_changes_nothing(
    ctx: Ctx, customer: Customer
) -> None:
    tech = _tech("t1")
    claim = _claim(ctx, customer, tech)
    version = PolicyVersion.objects.get(pk=Claim.objects.get().policy_version_id)
    version.rule_set = {**version.rule_set, "schema_version": 99}
    version.save()
    response = _start(tech, claim)
    assert response.status_code == 422
    assert "cannot be used" in response.json()["error"]["message"]
    assert Inspection.objects.count() == 0
    assert Claim.objects.get().status == ClaimStatus.OPENED


def test_deleted_claim_attempts_are_not_listed(ctx: Ctx, customer: Customer) -> None:
    tech = _tech("t1")
    claim = _claim(ctx, customer, tech)
    _start(tech, claim)
    Claim.all_objects.filter(pk=claim).update(deleted_at="2026-01-01T00:00:00Z")
    assert tech.get(f"/api/claims/{claim}/inspections").status_code == 404
    assert User.objects.filter(role=ROLE_TECHNICIAN).exists()
