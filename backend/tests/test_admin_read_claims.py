"""An Admin may read any claim and never change one (Story 7.3)."""

from typing import Any

import pytest
from django.test import Client
from django.utils import timezone

from claims.models import Answer, Claim, Inspection
from commands.models import AuditEntry
from customers.models import Customer
from tests.test_answers import _answer, _setup
from tests.test_approve import ctx  # noqa: F401
from tests.test_claim_photos import _image, _set, _upload
from tests.test_claims import customer  # noqa: F401
from tests.test_clauses import _storage, admin  # noqa: F401
from tests.test_rules_authoring import Ctx

pytestmark = pytest.mark.django_db
# ruff: noqa: F811


def test_an_admin_reads_the_claim_its_attempts_and_the_answers_read_only(
    ctx: Ctx, customer: Customer, admin: Client
) -> None:
    tech, inspection = _setup(ctx, customer)
    assert _answer(tech, inspection, "q1", False, 0, "a").status_code == 200
    claim = Claim.objects.get()
    got = admin.get(f"/api/claims/{claim.pk}")
    assert got.status_code == 200 and got.json()["result"]["claim_id"] == claim.claim_id
    attempts = admin.get(f"/api/claims/{claim.pk}/inspections").json()["result"]["items"]
    assert [a["id"] for a in attempts] == [inspection]
    state = admin.get(f"/api/inspections/{inspection}/state").json()["result"]
    assert [a["question_id"] for a in state["answered"]] == ["q1"]
    assert state["editable"] is False
    assert tech.get(f"/api/inspections/{inspection}/state").json()["result"]["editable"] is True


def test_an_admin_sees_the_photo_through_a_signed_url(
    ctx: Ctx, customer: Customer, admin: Client, _storage: None
) -> None:
    tech, _ = _setup(ctx, customer)
    claim = Claim.objects.get()
    photo = _upload(tech, _image()).json()["result"]["id"]
    assert _set(tech, str(claim.pk), photo, "p1").status_code == 200
    url = admin.get(f"/api/claim-photos/{photo}/url").json()["result"]["url"]
    response = admin.get(url)
    assert response.status_code == 200 and response["Cache-Control"] == "private, no-store"
    assert Client().get(url).status_code == 401


def test_a_soft_deleted_claim_is_not_found_for_an_admin(
    ctx: Ctx, customer: Customer, admin: Client
) -> None:
    _, inspection = _setup(ctx, customer)
    claim = Claim.objects.get()
    Claim.all_objects.filter(pk=claim.pk).update(deleted_at=timezone.now())
    assert admin.get(f"/api/claims/{claim.pk}").status_code == 404
    assert admin.get(f"/api/inspections/{inspection}/state").status_code == 404
    assert admin.get("/api/claims/999999").status_code == 404


def _json(client: Client, method: str, path: str, body: dict[str, Any]) -> Any:
    return getattr(client, method)(
        path, body, content_type="application/json", headers={"Idempotency-Key": "adm"}
    )


def test_every_write_command_is_refused_for_an_admin_and_changes_nothing(
    ctx: Ctx, customer: Customer, admin: Client, _storage: None
) -> None:
    tech, inspection = _setup(ctx, customer)
    claim = Claim.objects.get()
    assert _answer(tech, inspection, "q1", False, 0, "a").status_code == 200
    answer = Answer.objects.get()
    audit = AuditEntry.objects.count()
    attempts = Inspection.objects.count()
    calls = [
        _json(
            admin,
            "post",
            f"/api/inspections/{inspection}/answers",
            {"question_id": "q2", "value": "12.5", "expected_answer_seq": 1},
        ),
        _json(
            admin,
            "put",
            f"/api/inspections/{inspection}/answers/{answer.pk}",
            {"value": True, "expected_answer_seq": 1},
        ),
        _json(admin, "post", f"/api/inspections/{inspection}/submit", {"expected_answer_seq": 1}),
        admin.delete(f"/api/claims/{claim.pk}", headers={"Idempotency-Key": "adm"}),
        _json(admin, "post", f"/api/claims/{claim.pk}/photo", {"photo_id": "1"}),
        admin.delete(f"/api/claims/{claim.pk}/photo", headers={"Idempotency-Key": "adm"}),
        _json(admin, "post", f"/api/claims/{claim.pk}/inspections", {"mode": "form"}),
        admin.post("/api/claim-photos", {}, headers={"Idempotency-Key": "adm"}),
    ]
    assert [c.status_code for c in calls] == [403] * len(calls)
    assert Answer.objects.get().value is False and Inspection.objects.count() == attempts
    assert (
        Claim.objects.get().status == "gathering_evidence"
        and Claim.objects.get().deleted_at is None
    )
    assert AuditEntry.objects.count() == audit
