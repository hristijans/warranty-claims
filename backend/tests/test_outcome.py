from typing import Any

import pytest
from django.test import Client

from claims.models import Claim, ClaimStatus, Decision, Evaluation
from commands.models import AuditEntry, IdempotencyRecord
from customers.models import Customer
from policies.models import Clause, PolicyVersion
from tests.test_answers import _answer, _setup
from tests.test_approve import ctx  # noqa: F401
from tests.test_claim_policy import TEXT, _pin_text
from tests.test_claims import _tech, customer  # noqa: F401
from tests.test_clauses import _storage, admin  # noqa: F401
from tests.test_rules_authoring import Ctx
from tests.test_submit import _finish, _gap_rule_set, _submit

pytestmark = pytest.mark.django_db
# ruff: noqa: F811

WEAR = "Wear is excluded."


def _decided(ctx: Ctx, customer: Customer) -> tuple[Client, str, Claim]:
    tech, ins = _setup(ctx, customer)
    seq = _finish(tech, ins)
    assert _submit(tech, ins, seq).status_code == 200
    claim = Claim.objects.get()
    version = _pin_text(str(claim.pk))
    start = TEXT.index(WEAR)
    Evaluation.objects.filter(decisions__claim=claim).update(
        clause={
            "document_id": str(version.upload_id),
            "char_start": start,
            "char_end": start + len(WEAR),
        }
    )
    return tech, ins, claim


def _get(tech: Client, claim: Claim) -> Any:
    return tech.get(f"/api/claims/{claim.pk}/outcome")


@pytest.mark.parametrize(
    ("outcome", "message"),
    [
        ("replace", "Replace. The battery qualifies for replacement under the policy."),
        ("repair", "Repair. The battery qualifies for repair under the policy."),
        ("reject", "Reject. The battery does not qualify under the policy."),
    ],
)
def test_decided_claim_shows_fixed_message_clause_and_answers(
    ctx: Ctx, customer: Customer, _storage: None, outcome: str, message: str
) -> None:
    tech, _, claim = _decided(ctx, customer)
    Decision.objects.update(outcome=outcome)
    response = _get(tech, claim)
    assert response.status_code == 200, response.content
    result = response.json()["result"]
    assert (result["outcome"], result["message"]) == (outcome, message)
    assert result["clause"]["text"] == WEAR
    assert (result["clause"]["label"], result["clause"]["page"]) == ("C3", 2)
    assert [a["question_id"] for a in result["answers"]] == ["q1", "q2"]
    assert result["claim"]["status"] == "decided"
    assert result["claim"]["customer"]["name"] == customer.name
    assert result["claim"]["battery_type"]["name"]


def test_escalated_claim_shows_only_the_escalation_message(ctx: Ctx, customer: Customer) -> None:
    tech, ins = _setup(ctx, customer)
    PolicyVersion.objects.update(rule_set=_gap_rule_set().model_dump(mode="json"))
    _answer(tech, ins, "q1", False, 0, "a")
    _answer(tech, ins, "q2", "13.0", 1, "b")
    assert _submit(tech, ins, 2).status_code == 200
    claim = Claim.objects.get()
    result = _get(tech, claim).json()["result"]
    assert result["outcome"] == "awaiting_review"
    assert result["message"] == (
        "Your claim needs a review. An administrator will decide, and you'll be notified."
    )
    assert result["clause"] is None and result["answers"] == []
    assert result["claim"]["status"] == "awaiting_admin_decision"
    body = _get(tech, claim).content.decode().lower()
    assert "r1" not in body and "reject" not in body


def test_in_progress_claim_has_no_outcome(ctx: Ctx, customer: Customer) -> None:
    tech, ins = _setup(ctx, customer)
    claim = Claim.objects.get()
    for status in (ClaimStatus.OPENED, ClaimStatus.GATHERING_EVIDENCE):
        Claim.objects.update(status=status)
        response = _get(tech, claim)
        assert response.status_code == 422
        assert response.json()["error"]["code"] == "Validation"
        assert response.json()["error"]["message"] == "This claim has no outcome yet."


def test_unresolvable_clause_fails_with_validation(
    ctx: Ctx, customer: Customer, _storage: None
) -> None:
    tech, _, claim = _decided(ctx, customer)
    Evaluation.objects.filter(decisions__claim=claim).update(
        clause={"document_id": "d", "char_start": 1, "char_end": 2}
    )
    response = _get(tech, claim)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "Validation"
    assert "result" not in response.json()


def test_other_technician_anonymous_and_unknown_are_refused(
    ctx: Ctx, customer: Customer, _storage: None
) -> None:
    tech, _, claim = _decided(ctx, customer)
    other = _get(_tech("t2"), claim)
    assert (other.status_code, other.json()["error"]["code"]) == (403, "ForbiddenPrincipal")
    assert _get(Client(), claim).status_code == 401
    assert tech.get("/api/claims/9999/outcome").status_code == 404
    assert tech.get("/api/claims/abc/outcome").status_code == 404
    Claim.objects.update(deleted_at="2020-01-01T00:00:00Z")
    assert _get(tech, claim).status_code == 404


def test_reading_the_outcome_writes_nothing(ctx: Ctx, customer: Customer, _storage: None) -> None:
    tech, _, claim = _decided(ctx, customer)
    before = (
        AuditEntry.objects.count(),
        IdempotencyRecord.objects.count(),
        Decision.objects.count(),
    )
    assert _get(tech, claim).status_code == 200
    assert (
        AuditEntry.objects.count(),
        IdempotencyRecord.objects.count(),
        Decision.objects.count(),
    ) == before


def test_stored_clause_rows_give_the_label_and_id(
    ctx: Ctx, customer: Customer, _storage: None
) -> None:
    tech, _, claim = _decided(ctx, customer)
    version = claim.policy_version
    attempt = version.upload.attempts.get(status="succeeded")
    start = TEXT.index(WEAR)
    stored = Clause.objects.create(
        attempt=attempt, label=7, char_start=start, char_end=start + len(WEAR)
    )
    result = _get(tech, claim).json()["result"]
    assert (result["clause"]["id"], result["clause"]["label"]) == (str(stored.pk), "C7")
    assert result["clause"]["text"] == WEAR
