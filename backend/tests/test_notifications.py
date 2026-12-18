"""Notifications and the bell (Story 8.1), and the escalation notice (Story 8.2)."""

from typing import Any

import pytest
from django.test import Client
from notifications.models import Notification
from notifications.service import notify

from accounts.models import ROLE_ADMIN, User
from catalog.models import BatteryType, Brand
from claims.models import Claim
from commands.models import AuditEntry
from customers.models import Customer
from policies.models import PolicyVersion
from tests.test_answers import _answer, _setup
from tests.test_approve import ctx  # noqa: F401
from tests.test_claims import customer  # noqa: F401
from tests.test_clauses import admin  # noqa: F401
from tests.test_policies import (
    LONG_TEXT,
    _create,
    _result,
    brand,  # noqa: F401
    category,  # noqa: F401
    sent,  # noqa: F401
    types,  # noqa: F401
)
from tests.test_policies import _storage as _policy_storage  # noqa: F401
from tests.test_rules_authoring import Ctx
from tests.test_submit import _gap_rule_set, _submit

pytestmark = pytest.mark.django_db
# ruff: noqa: F811


def _client_for(user: User) -> Client:
    client = Client()
    client.force_login(user)
    return client


def _mark(client: Client, pk: Any, key: str = "k") -> Any:
    return client.post(f"/api/notifications/{pk}/read", headers={"Idempotency-Key": key})


def _escalate(ctx: Ctx, customer: Customer) -> tuple[Client, str]:
    tech, ins = _setup(ctx, customer)
    PolicyVersion.objects.update(rule_set=_gap_rule_set().model_dump(mode="json"))
    _answer(tech, ins, "q1", False, 0, "a")
    _answer(tech, ins, "q2", "13.0", 1, "b")
    return tech, ins


def test_creating_the_same_notice_twice_keeps_one() -> None:
    user = User.objects.create_user(username="n1", password="x", role=ROLE_ADMIN)
    assert notify([user], "claim_escalated", "5", "Claim CL-000005 awaiting review") == 1
    notify([user], "claim_escalated", "5", "Claim CL-000005 awaiting review")
    assert Notification.objects.count() == 1


def test_list_unread_and_mark_read(admin: Client) -> None:
    me = User.objects.get(username="u-admin")
    notify([me], "claim_escalated", "1", "Claim CL-000001 awaiting review")
    notify([me], "claim_decided", "2", "Claim CL-000002: Repair")
    listed = admin.get("/api/notifications").json()["result"]
    assert listed["unread"] == 2
    assert [n["kind"] for n in listed["items"]] == ["claim_decided", "claim_escalated"]
    assert admin.get("/api/notifications/unread").json()["result"] == {"unread": 2}
    first = listed["items"][0]
    done = _mark(admin, first["id"])
    assert done.status_code == 200 and done.json()["result"]["read"] is True
    assert admin.get("/api/notifications/unread").json()["result"]["unread"] == 1
    # reading twice, even with a new key, changes nothing and audits once
    assert _mark(admin, first["id"], "k2").status_code == 200
    assert AuditEntry.objects.filter(command="notification.read").count() == 1


def test_only_the_newest_twenty_are_listed(admin: Client) -> None:
    me = User.objects.get(username="u-admin")
    for i in range(25):
        notify([me], "claim_decided", str(i), f"Claim {i}")
    listed = admin.get("/api/notifications").json()["result"]
    assert len(listed["items"]) == 20 and listed["unread"] == 25


def test_another_users_notification_is_not_found_and_unauthenticated_is_401(
    admin: Client,
) -> None:
    other = User.objects.create_user(username="other", password="x", role=ROLE_ADMIN)
    notify([other], "claim_decided", "9", "Claim 9: Reject")
    theirs = Notification.objects.get()
    assert _mark(admin, theirs.pk).status_code == 404
    assert _mark(admin, "abc").status_code == 404
    theirs.refresh_from_db()
    assert theirs.read_at is None
    anon = Client()
    assert anon.get("/api/notifications").status_code == 401
    assert anon.get("/api/notifications/unread").status_code == 401
    assert _mark(anon, theirs.pk).status_code == 401
    assert admin.get("/api/notifications").json()["result"]["items"] == []


def test_replayed_mark_read_with_the_same_key_returns_the_stored_response(admin: Client) -> None:
    me = User.objects.get(username="u-admin")
    notify([me], "claim_decided", "2", "Claim 2: Repair")
    pk = Notification.objects.get().pk
    assert _mark(admin, pk, "same").json() == _mark(admin, pk, "same").json()
    assert AuditEntry.objects.filter(command="notification.read").count() == 1


def test_escalating_notifies_every_admin_once_and_a_replay_adds_none(
    ctx: Ctx, customer: Customer
) -> None:
    tech, ins = _escalate(ctx, customer)
    a = User.objects.create_user(username="adm-a", password="x", role=ROLE_ADMIN)
    b = User.objects.create_user(username="adm-b", password="x", role=ROLE_ADMIN)
    User.objects.create_user(username="gone", password="x", role=ROLE_ADMIN, is_active=False)
    assert _submit(tech, ins, 2).status_code == 200
    assert _submit(tech, ins, 2).status_code == 200  # same key: replayed
    claim = Claim.objects.get()
    rows = Notification.objects.filter(kind="claim_escalated")
    everyone = set(
        User.objects.filter(role=ROLE_ADMIN, is_active=True).values_list("pk", flat=True)
    )
    assert {a.pk, b.pk} <= everyone
    assert sorted(r.recipient_id for r in rows) == sorted(everyone)
    assert {r.label for r in rows} == {f"Claim {claim.claim_id} awaiting review"}
    assert {r.target_id for r in rows} == {str(claim.pk)}
    assert claim.escalated_at is not None
    assert not Notification.objects.filter(recipient__role="technician").exists()


def test_an_engine_decision_creates_no_notification(ctx: Ctx, customer: Customer) -> None:
    from tests.test_submit import _finish

    tech, ins = _setup(ctx, customer)
    User.objects.create_user(username="adm-a", password="x", role=ROLE_ADMIN)
    seq = _finish(tech, ins)
    assert _submit(tech, ins, seq).status_code == 200
    assert Notification.objects.count() == 0


def test_a_ready_policy_notifies_the_uploader_once(
    admin: Client,
    brand: Brand,
    types: list[BatteryType],
    sent: list[tuple[int, int]],
) -> None:
    upload_id, attempt = _create(admin, brand, types)
    fields: dict[str, Any] = {"outcome": "success", "text": LONG_TEXT, "page_offsets": [0]}
    assert _result(Client(), upload_id, attempt.pk, **fields).status_code == 200
    assert _result(Client(), upload_id, attempt.pk, **fields).status_code == 200
    note = Notification.objects.get()
    assert (note.kind, note.target_id) == ("policy_ready", str(PolicyVersion.objects.get().pk))
    assert note.label == "Ingestion completed, ready for review"
    assert note.recipient.username == "u-admin"


def test_a_failed_extraction_creates_none(
    admin: Client,
    brand: Brand,
    types: list[BatteryType],
    sent: list[tuple[int, int]],
) -> None:
    upload_id, attempt = _create(admin, brand, types)
    assert _result(Client(), upload_id, attempt.pk, outcome="failed").status_code == 200
    assert Notification.objects.count() == 0


def test_a_notice_carries_no_customer_contact_data(ctx: Ctx, customer: Customer) -> None:
    tech, ins = _escalate(ctx, customer)
    User.objects.create_user(username="adm-a", password="x", role=ROLE_ADMIN)
    _submit(tech, ins, 2)
    text = " ".join(f"{n.label} {n.target_id}" for n in Notification.objects.all())
    for secret in (customer.name, customer.email, customer.phone):
        assert secret not in text
