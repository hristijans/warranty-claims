"""The Awaiting review queue, the escalation review and deciding a claim (Stories 8.2-8.4)."""

import io
from typing import Any

import pytest
from django.test import Client
from django.utils import timezone
from notifications.models import Notification
from pypdf import PdfReader

from accounts.models import ROLE_ADMIN, User
from claims.escalation_api import REASON_SENTENCES, sentence_for
from claims.models import Claim, Decision, Evaluation
from commands.models import AuditEntry
from customers.models import Customer
from engine import EscalationReason
from policies.models import PolicyVersion
from tests.test_answers import _answer, _setup
from tests.test_approve import ctx  # noqa: F401
from tests.test_claim_policy import TEXT, _pin_text
from tests.test_claims import customer  # noqa: F401
from tests.test_clauses import _storage, admin, technician  # noqa: F401
from tests.test_rules_authoring import Ctx
from tests.test_submit import _gap_rule_set, _submit

pytestmark = pytest.mark.django_db
# ruff: noqa: F811

WEAR = "Wear is excluded."


def _escalated(ctx: Ctx, customer: Customer) -> tuple[Client, str, Claim]:
    tech, ins = _setup(ctx, customer)
    PolicyVersion.objects.update(rule_set=_gap_rule_set().model_dump(mode="json"))
    _answer(tech, ins, "q1", False, 0, "a")
    _answer(tech, ins, "q2", "13.0", 1, "b")
    assert _submit(tech, ins, 2).status_code == 200
    return tech, ins, Claim.objects.get()


def _decide(client: Client, claim: Claim, outcome: str, reason: str = "", key: str = "d1") -> Any:
    return client.post(
        f"/api/claims/{claim.pk}/decide",
        {"outcome": outcome, "reason": reason},
        content_type="application/json",
        headers={"Idempotency-Key": key},
    )


def _queue(client: Client, **query: Any) -> Any:
    return client.get("/api/claims/awaiting-review", query)


# ---- 8.2 queue ----


def test_queue_lists_escalated_claims_oldest_first(
    ctx: Ctx, customer: Customer, admin: Client
) -> None:
    _, _, claim = _escalated(ctx, customer)
    older = Claim.objects.create(
        owner=claim.owner,
        customer=customer,
        brand=claim.brand,
        battery_type=claim.battery_type,
        serial_number="S-OLD",
        purchase_date=claim.purchase_date,
        as_of_date=claim.as_of_date,
        policy_version=claim.policy_version,
        status="awaiting_admin_decision",
        escalated_at=claim.escalated_at - timezone.timedelta(hours=3),
    )
    result = _queue(admin).json()["result"]
    assert result["total"] == 2
    assert [r["id"] for r in result["items"]] == [str(older.pk), str(claim.pk)]
    first = result["items"][1]
    assert first["customer"]["name"] == customer.name and first["waiting_since"]
    assert first["outcome"] == "awaiting_review"


def test_queue_hides_deleted_and_decided_claims_and_pages_at_25(
    ctx: Ctx, customer: Customer, admin: Client
) -> None:
    _, _, claim = _escalated(ctx, customer)
    for i in range(26):
        Claim.objects.create(
            owner=claim.owner,
            customer=customer,
            brand=claim.brand,
            battery_type=claim.battery_type,
            serial_number=f"S{i}",
            purchase_date=claim.purchase_date,
            as_of_date=claim.as_of_date,
            policy_version=claim.policy_version,
            status="awaiting_admin_decision",
            escalated_at=claim.escalated_at + timezone.timedelta(minutes=i + 1),
        )
    page = _queue(admin).json()["result"]
    assert (page["total"], len(page["items"]), page["items"][0]["id"]) == (27, 25, str(claim.pk))
    assert len(_queue(admin, page=2).json()["result"]["items"]) == 2
    Claim.all_objects.filter(pk=claim.pk).update(deleted_at=timezone.now())
    assert _queue(admin).json()["result"]["total"] == 26
    Claim.all_objects.filter(status="awaiting_admin_decision").update(status="decided")
    empty = _queue(admin).json()["result"]
    assert (empty["total"], empty["items"]) == (0, [])


def test_queue_is_for_admins_only(technician: Client) -> None:
    assert _queue(technician).status_code == 403
    assert _queue(Client()).status_code == 401


# ---- 8.3 review ----


def test_every_escalation_reason_has_a_code_sentence() -> None:
    assert {str(r) for r in EscalationReason} == {str(k) for k in REASON_SENTENCES}
    for reason in EscalationReason:
        assert sentence_for(str(reason), "Voltage", "13.0").strip()


def test_gap_review_names_the_fact_and_answer_and_never_interprets_text(
    ctx: Ctx, customer: Customer, admin: Client
) -> None:
    _, _, claim = _escalated(ctx, customer)
    got = admin.get(f"/api/claims/{claim.pk}/escalation")
    assert got.status_code == 200, got.content
    result = got.json()["result"]
    assert result["reason"] == "gap"
    assert result["sentence"] == "Voltage of 13.0 falls between two policy ranges."
    assert result["facts"] == [{"id": "volts", "name": "Voltage", "answer": "13.0"}]
    assert [a["question_id"] for a in result["answers"]] == ["q1", "q2"]
    assert result["customer"]["email"] == customer.email
    assert result["claim"]["outcome"] == "awaiting_review"


def test_a_cited_rule_shows_its_quoted_clause(
    ctx: Ctx, customer: Customer, admin: Client, _storage: None
) -> None:
    _, _, claim = _escalated(ctx, customer)
    version = _pin_text(str(claim.pk))
    start = TEXT.index(WEAR)
    rule_set = _gap_rule_set().model_dump(mode="json")
    rule_set["rules"][0]["source_clause"] = {
        "document_id": str(version.upload_id),
        "char_start": start,
        "char_end": start + len(WEAR),
    }
    PolicyVersion.objects.update(rule_set=rule_set)
    Evaluation.objects.filter(claim=claim).update(
        detail={"reason": "rule", "rule_ids": ["r1"], "fact_ids": []}
    )
    result = admin.get(f"/api/claims/{claim.pk}/escalation").json()["result"]
    assert [r["id"] for r in result["rules"]] == ["r1"]
    assert result["rules"][0]["clause"]["text"] == WEAR
    assert "administrator" in result["sentence"]


def test_review_data_is_admin_only_and_needs_an_awaiting_claim(
    ctx: Ctx, customer: Customer, admin: Client
) -> None:
    tech, _, claim = _escalated(ctx, customer)
    url = f"/api/claims/{claim.pk}/escalation"
    assert tech.get(url).status_code == 403
    assert Client().get(url).status_code == 401
    assert admin.get("/api/claims/99999/escalation").status_code == 404
    Claim.all_objects.update(status="decided")
    assert admin.get(url).status_code == 409
    out = tech.get(f"/api/claims/{claim.pk}/outcome").json()
    assert "gap" not in str(out) and "Voltage of" not in str(out)


# ---- 8.4 decide ----


def test_admin_decides_once_and_the_technician_is_told(
    ctx: Ctx, customer: Customer, admin: Client
) -> None:
    tech, _, claim = _escalated(ctx, customer)
    done = _decide(admin, claim, "repair", "Within goodwill limits.")
    assert done.status_code == 200, done.content
    assert done.json()["result"]["status"] == "decided"
    decision = Decision.objects.get()
    assert (decision.outcome, decision.decided_by, decision.reason) == (
        "repair",
        "admin",
        "Within goodwill limits.",
    )
    assert decision.evaluation.kind == "escalation"
    note = Notification.objects.get(kind="claim_decided")
    assert (note.recipient_id, note.label) == (claim.owner_id, f"Claim {claim.claim_id}: Repair")
    audit = list(AuditEntry.objects.filter(command="claim.decide"))
    assert len(audit) == 2
    assert "Within goodwill" not in str([(a.before, a.after) for a in audit])
    assert next(a for a in audit if a.target_type == "decision").after["has_reason"] is True
    outcome = tech.get(f"/api/claims/{claim.pk}/outcome").json()["result"]
    assert outcome["outcome"] == "repair" and outcome["reason"] == "Within goodwill limits."
    assert "admin" not in str(outcome).lower().replace("administrator", "")


def test_a_second_decide_or_a_replay_changes_nothing(
    ctx: Ctx, customer: Customer, admin: Client
) -> None:
    _, _, claim = _escalated(ctx, customer)
    other = User.objects.create_user(username="adm2", password="x", role=ROLE_ADMIN)
    second = Client()
    second.force_login(other)
    first = _decide(admin, claim, "reject", key="same")
    assert _decide(admin, claim, "reject", key="same").json() == first.json()
    late = _decide(second, claim, "replace", key="other")
    assert late.status_code == 409 and late.json()["error"]["code"] == "StaleClaimState"
    assert Decision.objects.count() == 1 and Decision.objects.get().outcome == "reject"
    assert Notification.objects.filter(kind="claim_decided").count() == 1
    assert AuditEntry.objects.filter(command="claim.decide").count() == 2


def test_decide_rejects_wrong_roles_bad_input_and_open_claims(
    ctx: Ctx, customer: Customer, admin: Client
) -> None:
    tech, ins, claim = _escalated(ctx, customer)
    assert _decide(tech, claim, "reject").status_code == 403
    assert _decide(Client(), claim, "reject").status_code == 401
    assert _decide(admin, claim, "approve").status_code == 422
    assert _decide(admin, claim, "reject", "x" * 501).status_code == 422
    assert Decision.objects.count() == 0 and Claim.objects.get().status != "decided"
    Claim.all_objects.update(status="gathering_evidence")
    assert _decide(admin, claim, "reject", key="k9").status_code == 409


def test_a_reason_stays_off_the_pdf_and_an_admin_decision_shows_the_rule_clause(
    ctx: Ctx, customer: Customer, admin: Client, _storage: None
) -> None:
    tech, _, claim = _escalated(ctx, customer)
    version = _pin_text(str(claim.pk))
    start = TEXT.index(WEAR)
    rule_set = _gap_rule_set().model_dump(mode="json")
    rule_set["rules"][0]["source_clause"] = {
        "document_id": str(version.upload_id),
        "char_start": start,
        "char_end": start + len(WEAR),
    }
    PolicyVersion.objects.update(rule_set=rule_set)
    Evaluation.objects.filter(claim=claim).update(
        detail={"reason": "rule", "rule_ids": ["r1"], "fact_ids": []}
    )
    assert _decide(admin, claim, "reject", "Secret goodwill note").status_code == 200
    outcome = tech.get(f"/api/claims/{claim.pk}/outcome").json()["result"]
    assert outcome["clause"]["text"] == WEAR
    pdf = tech.get(f"/api/claims/{claim.pk}/outcome.pdf")
    assert pdf.status_code == 200
    text = " ".join(p.extract_text() for p in PdfReader(io.BytesIO(pdf.content)).pages)
    assert "Secret goodwill" not in text and "Wear is excluded" in " ".join(text.split())


def test_a_decision_without_a_rule_clause_shows_only_the_reason(
    ctx: Ctx, customer: Customer, admin: Client
) -> None:
    tech, _, claim = _escalated(ctx, customer)
    assert _decide(admin, claim, "replace", "Goodwill").status_code == 200
    outcome = tech.get(f"/api/claims/{claim.pk}/outcome").json()["result"]
    assert outcome["clause"] is None and outcome["reason"] == "Goodwill"
    assert outcome["message"].startswith("Replace.")
