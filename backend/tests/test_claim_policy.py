import pytest
from django.core.files.base import ContentFile
from django.test import Client

from claims.models import Claim
from customers.models import Customer
from policies.models import AttemptStatus, Clause, GuidanceText, PolicyVersion
from tests.test_approve import ctx  # noqa: F401
from tests.test_claims import _tech, customer  # noqa: F401
from tests.test_clauses import _storage, admin  # noqa: F401
from tests.test_inspections import _claim
from tests.test_rules_authoring import Ctx

pytestmark = pytest.mark.django_db
# ruff: noqa: F811

TEXT = "Cells are covered.\n\nGuidance: be kind to customers.\n\nWear is excluded."


def _pin_text(claim_id: str) -> PolicyVersion:
    version: PolicyVersion = PolicyVersion.objects.get(
        pk=Claim.objects.get(pk=claim_id).policy_version_id
    )
    attempt = version.upload.attempts.get(status=AttemptStatus.SUCCEEDED)
    attempt.text_file.save("t.txt", ContentFile(TEXT.encode()))
    attempt.page_offsets = [0, 40]
    attempt.save()
    Clause.objects.filter(attempt=attempt).delete()  # re-derived from the new text
    return version


def test_owner_reads_the_clauses_and_guidance_of_the_pinned_version_only(
    ctx: Ctx, customer: Customer, _storage: None
) -> None:
    tech = _tech("t1")
    claim_id = _claim(ctx, customer, tech)
    version = _pin_text(claim_id)
    start = TEXT.index("Guidance")
    GuidanceText.objects.create(
        version=version,
        document_id=str(version.upload_id),
        char_start=start,
        char_end=start + len("Guidance: be kind to customers."),
        created_by="1",
    )
    response = tech.get(f"/api/claims/{claim_id}/policy")
    assert response.status_code == 200, response.content
    result = response.json()["result"]
    assert [c["text"] for c in result["clauses"]] == [
        "Cells are covered.",
        "Guidance: be kind to customers.",
        "Wear is excluded.",
    ]
    assert [g["text"] for g in result["guidance"]] == ["Guidance: be kind to customers."]
    assert result["clauses"][2]["page"] == 2
    assert set(result) == {"claim_id", "brand", "guidance", "clauses"}
    body = response.content.decode()
    assert "rule_set" not in body and "facts" not in body


def test_other_technician_and_other_roles_are_refused(
    ctx: Ctx, customer: Customer, _storage: None
) -> None:
    tech = _tech("t1")
    claim_id = _claim(ctx, customer, tech)
    _pin_text(claim_id)
    assert _tech("t2").get(f"/api/claims/{claim_id}/policy").status_code == 403
    assert Client().get(f"/api/claims/{claim_id}/policy").status_code in (401, 403)
    assert tech.get("/api/claims/9999/policy").status_code == 404
    assert tech.get("/api/claims/abc/policy").status_code == 404


def test_a_policy_without_stored_text_reads_as_empty(ctx: Ctx, customer: Customer) -> None:
    tech = _tech("t1")
    claim_id = _claim(ctx, customer, tech)
    version = PolicyVersion.objects.get(pk=Claim.objects.get(pk=claim_id).policy_version_id)
    version.upload.attempts.update(text_file="")
    result = tech.get(f"/api/claims/{claim_id}/policy").json()["result"]
    assert result["clauses"] == [] and result["guidance"] == []
