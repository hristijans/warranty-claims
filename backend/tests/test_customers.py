import logging
from typing import Any

import pytest
from django.test import Client

from accounts.models import ROLE_ADMIN, ROLE_TECHNICIAN, User
from commands.models import AuditEntry, IdempotencyRecord
from customers.models import Customer

pytestmark = pytest.mark.django_db

PASSWORD = "correct-horse-battery"
PERSON: dict[str, Any] = {
    "kind": "person",
    "name": "Zelda Quimby",
    "phone": "+44 7700 900123",
    "email": "zelda.quimby@example.com",
    "address": "12 Marlow Street",
}
COMPANY: dict[str, Any] = {
    "kind": "company",
    "name": "Quimby Garage Ltd",
    "contact_person": "Ned Quimby",
    "phone": "020-7946-0000",
    "email": "ned@quimby-garage.example",
}
SECRETS = ["Zelda", "7700 900123", "zelda.quimby", "Marlow", "Quimby Garage", "Ned", "7946-0000"]


def _client(role: str) -> Client:
    user = User.objects.create_user(username=f"u-{role}", password=PASSWORD, role=role)
    client = Client()
    client.force_login(user)
    return client


@pytest.fixture
def admin() -> Client:
    return _client(ROLE_ADMIN)


@pytest.fixture
def technician() -> Client:
    return _client(ROLE_TECHNICIAN)


def _post(client: Client, body: dict[str, Any], key: str = "k1") -> Any:
    return client.post(
        "/api/customers", body, content_type="application/json", headers={"Idempotency-Key": key}
    )


def _patch(client: Client, cid: object, body: dict[str, Any], key: str = "k1") -> Any:
    return client.patch(
        f"/api/customers/{cid}",
        body,
        content_type="application/json",
        headers={"Idempotency-Key": key},
    )


def _make(**over: Any) -> Customer:
    data = {"kind": "person", "name": "A", "phone": "123456", "email": "a@example.com"} | over
    customer: Customer = Customer.objects.create(**data)
    return customer


def test_anonymous_is_401() -> None:
    client = Client()
    assert client.get("/api/customers").status_code == 401
    assert client.get("/api/customers/1").status_code == 401
    assert _post(client, PERSON).status_code == 401
    assert _patch(client, 1, PERSON).status_code == 401
    assert Customer.objects.count() == 0


@pytest.mark.parametrize("body", [PERSON, COMPANY])
def test_technician_and_admin_create(technician: Client, body: dict[str, Any]) -> None:
    response = _post(technician, body)
    assert response.status_code == 200
    result = response.json()["result"]
    assert result["name"] == body["name"] and result["kind"] == body["kind"]
    assert Customer.objects.count() == 1


def test_person_ignores_contact_person(admin: Client) -> None:
    _post(admin, PERSON | {"contact_person": "Someone"})
    assert Customer.objects.get().contact_person == ""


@pytest.mark.parametrize(
    ("body", "field"),
    [
        (PERSON | {"name": "  "}, "name"),
        (PERSON | {"name": "x" * 101}, "name"),
        (PERSON | {"phone": "12345"}, "phone"),
        (PERSON | {"phone": "1" * 21}, "phone"),
        (PERSON | {"phone": "12-34-ab-56"}, "phone"),
        (PERSON | {"email": "nope"}, "email"),
        (PERSON | {"email": ""}, "email"),
        (COMPANY | {"contact_person": ""}, "contact_person"),
        (PERSON | {"address": "x" * 501}, "address"),
    ],
)
def test_validation_failures(technician: Client, body: dict[str, Any], field: str) -> None:
    response = _post(technician, body)
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "Validation"
    assert error["details"][0]["field"] == field
    assert Customer.objects.count() == 0


def test_names_are_trimmed_and_boundaries_pass(technician: Client) -> None:
    body = PERSON | {"name": "  " + "x" * 100 + "  ", "phone": " +1 23-45 6 "}
    assert _post(technician, body).status_code == 200
    customer = Customer.objects.get()
    assert customer.name == "x" * 100 and customer.phone == "+1 23-45 6"


def test_audit_never_holds_contact_values(admin: Client, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    cid = _post(admin, PERSON, "a").json()["result"]["id"]
    _post(admin, COMPANY, "b")
    _patch(
        admin,
        cid,
        {k: v for k, v in PERSON.items() if k != "kind"} | {"name": "Zelda Quimby-Smith"},
        "c",
    )
    entries = list(AuditEntry.objects.order_by("pk"))
    assert [e.command for e in entries] == ["customer.create", "customer.create", "customer.update"]
    dump = " ".join(f"{e.target_id} {e.before} {e.after}" for e in entries) + caplog.text
    for secret in SECRETS + ["Quimby-Smith"]:
        assert secret not in dump
    assert entries[2].after == {"changed": ["name"]}
    assert entries[0].after["fields"] == ["address", "contact_person", "email", "name", "phone"]


def test_replay_creates_one_customer_and_one_audit_row(technician: Client) -> None:
    first = _post(technician, PERSON, "same")
    second = _post(technician, PERSON, "same")
    assert first.json() == second.json()
    assert Customer.objects.count() == 1
    assert AuditEntry.objects.count() == 1
    assert IdempotencyRecord.objects.count() == 1


def test_update_replay(admin: Client) -> None:
    cid = _make().pk
    body = {"name": "B", "phone": "123456", "email": "a@example.com"}
    assert _patch(admin, cid, body, "u").json() == _patch(admin, cid, body, "u").json()
    assert AuditEntry.objects.count() == 1


def test_technician_cannot_edit(technician: Client) -> None:
    customer = _make()
    response = _patch(
        technician, customer.pk, {"name": "B", "phone": "123456", "email": "a@example.com"}
    )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "ForbiddenPrincipal"
    customer.refresh_from_db()
    assert customer.name == "A" and AuditEntry.objects.count() == 0


def test_edit_keeps_kind_and_validates_company_fields(admin: Client) -> None:
    customer = _make(kind="company", name="Co", contact_person="C")
    ok = _patch(
        admin,
        customer.pk,
        {
            "name": "Co2",
            "contact_person": "D",
            "phone": "123456",
            "email": "a@example.com",
            "kind": "person",
        },
    )
    assert ok.status_code == 200
    customer.refresh_from_db()
    assert customer.kind == "company" and customer.contact_person == "D"
    bad = _patch(
        admin,
        customer.pk,
        {"name": "Co2", "contact_person": "", "phone": "123456", "email": "a@example.com"},
        "k2",
    )
    assert bad.status_code == 422


def test_get_one_and_unknown(technician: Client) -> None:
    customer = _make()
    assert technician.get(f"/api/customers/{customer.pk}").json()["result"]["name"] == "A"
    assert technician.get("/api/customers/999").status_code == 404
    assert technician.get("/api/customers/abc").status_code == 404


def test_list_sorted_by_name_and_paged(technician: Client) -> None:
    for i in range(30):
        _make(name=f"C{i:02d}")
    page1 = technician.get("/api/customers").json()["result"]
    assert page1["total"] == 30 and page1["page_size"] == 25
    assert [c["name"] for c in page1["items"]][:2] == ["C00", "C01"] and len(page1["items"]) == 25
    page2 = technician.get("/api/customers?page=2").json()["result"]
    assert [c["name"] for c in page2["items"]] == [f"C{i:02d}" for i in range(25, 30)]
    assert technician.get("/api/customers?page=99").json()["result"]["page"] == 2


def test_search_is_case_insensitive_over_every_field_and_paged_on_the_backend(
    technician: Client,
) -> None:
    _make(name="Ada Lovelace", phone="555111", email="ada@math.example")
    _make(
        kind="company",
        name="Engine Co",
        contact_person="Charles Babbage",
        phone="555222",
        email="e@x.example",
    )
    _make(name="Other", phone="999999", email="o@y.example")

    def names(q: str) -> list[str]:
        return [
            c["name"] for c in technician.get("/api/customers", {"q": q}).json()["result"]["items"]
        ]

    assert names("LOVELACE") == ["Ada Lovelace"]
    assert names("babbage") == ["Engine Co"]
    assert names("555") == ["Ada Lovelace", "Engine Co"]
    assert names("MATH.example") == ["Ada Lovelace"]
    assert names("no such") == []
    assert technician.get("/api/customers", {"q": "no such"}).json()["result"]["total"] == 0
    assert names("%") == [] and names("_") == []
