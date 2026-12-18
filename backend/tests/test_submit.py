from typing import Any

import pytest
from django.db import IntegrityError, transaction
from django.test import Client
from django.utils import timezone

from claims.models import Answer, Claim, Decision, Evaluation, Inspection
from commands.models import AuditEntry, IdempotencyRecord
from customers.models import Customer
from engine import And, BooleanValue, Comparison, InRange, Not, Outcome, Rule, RuleSet
from policies.models import PolicyVersion
from tests.test_answers import (
    CLAUSE,
    _answer,
    _edit,
    _interval,
    _rule_set,
    _setup,
    _state,
)
from tests.test_approve import ctx  # noqa: F401
from tests.test_claims import _tech, customer  # noqa: F401
from tests.test_clauses import _storage, admin  # noqa: F401
from tests.test_inspections import _start
from tests.test_rules_authoring import Ctx

pytestmark = pytest.mark.django_db
# ruff: noqa: F811


def _submit(client: Client, inspection: str, seq: int, key: str = "sub") -> Any:
    return client.post(
        f"/api/inspections/{inspection}/submit",
        {"expected_answer_seq": seq},
        content_type="application/json",
        headers={"Idempotency-Key": key},
    )


def _gap_rule_set() -> RuleSet:
    """Like the answers rule set, but 12.0 up to 14.0 matches no rule."""
    base = _rule_set()
    no = Not(operand=Comparison(fact_id="swollen", op="eq", value=BooleanValue(value=True)))
    reject = Rule(
        id="r3",
        condition=And(operands=(no, InRange(fact_id="volts", interval=_interval("14.0", "16.0")))),
        outcome=Outcome.REJECT,
        source_clause=CLAUSE,
    )
    return base.model_copy(update={"rules": (base.rules[0], base.rules[1], reject)})


def _finish(tech: Client, ins: str) -> int:
    _answer(tech, ins, "q1", False, 0, "a")
    assert _answer(tech, ins, "q2", "12.5", 1, "b").status_code == 200
    return 2


def test_recommendation_creates_one_decision_and_locks_the_claim(
    ctx: Ctx, customer: Customer
) -> None:
    tech, ins = _setup(ctx, customer)
    seq = _finish(tech, ins)
    second = _start(tech, str(Claim.objects.get().pk), "s2").json()["result"]["id"]
    response = _submit(tech, ins, seq)
    assert response.status_code == 200, response.content
    result = response.json()["result"]
    assert (result["status"], result["outcome"]) == ("decided", "reject")
    claim = Claim.objects.get()
    decision = Decision.objects.get()
    evaluation = Evaluation.objects.get(inspection_id=ins, superseded_at__isnull=True)
    assert (decision.claim_id, decision.evaluation_id) == (claim.pk, evaluation.pk)
    assert (decision.outcome, decision.decided_by, decision.reason) == (
        "reject",
        "engine_on_submit",
        "",
    )
    assert Inspection.objects.get(pk=second).deleted_at is not None
    assert Inspection.objects.get(pk=ins).deleted_at is None
    rows = AuditEntry.objects.filter(command="inspection.submit")
    assert sorted(r.target_type for r in rows) == ["claim", "decision", "inspection"]
    insp_row = rows.get(target_type="inspection")
    assert insp_row.after["deleted_inspection_ids"] == [str(second)]
    claim_row = rows.get(target_type="claim")
    assert (claim_row.before, claim_row.after) == (
        {"status": "gathering_evidence"},
        {"status": "decided"},
    )
    assert "12.5" not in str(list(rows.values_list("before", "after")))
    got = tech.get(f"/api/claims/{claim.pk}").json()["result"]
    assert (got["status"], got["outcome"]) == ("decided", "reject")


def test_escalation_waits_for_an_admin_without_a_decision(ctx: Ctx, customer: Customer) -> None:
    tech, ins = _setup(ctx, customer)
    PolicyVersion.objects.update(rule_set=_gap_rule_set().model_dump(mode="json"))
    _answer(tech, ins, "q1", False, 0, "a")
    _answer(tech, ins, "q2", "13.0", 1, "b")
    assert Evaluation.objects.get(superseded_at__isnull=True).kind == "escalation"
    response = _submit(tech, ins, 2)
    assert response.status_code == 200, response.content
    result = response.json()["result"]
    assert (result["status"], result["outcome"]) == ("awaiting_admin_decision", "awaiting_review")
    assert Decision.objects.count() == 0
    rows = AuditEntry.objects.filter(command="inspection.submit")
    assert sorted(r.target_type for r in rows) == ["claim", "inspection"]
    got = tech.get(f"/api/claims/{Claim.objects.get().pk}").json()["result"]
    assert got["outcome"] == "awaiting_review"


def test_not_finished_stale_and_closed_change_nothing(ctx: Ctx, customer: Customer) -> None:
    tech, ins = _setup(ctx, customer)
    early = _submit(tech, ins, 0, "a")
    assert (early.status_code, early.json()["error"]["code"]) == (422, "Validation")
    assert early.json()["error"]["message"] == "Answer every question before submitting."
    seq = _finish(tech, ins)
    stale = _submit(tech, ins, seq - 1, "b")
    assert (stale.status_code, stale.json()["error"]["code"]) == (409, "StaleClaimState")
    assert Decision.objects.count() == 0 and Claim.objects.get().status == "gathering_evidence"
    assert _submit(tech, ins, seq, "c").status_code == 200
    again = _submit(tech, ins, seq, "d")
    assert (again.status_code, again.json()["error"]["code"]) == (409, "InspectionClosed")
    assert Decision.objects.count() == 1


def test_missing_evaluation_is_evaluated_and_stored(ctx: Ctx, customer: Customer) -> None:
    tech, ins = _setup(ctx, customer)
    seq = _finish(tech, ins)
    Evaluation.objects.filter(answer_seq=seq).delete()
    assert _submit(tech, ins, seq).status_code == 200
    stored = Evaluation.objects.get(answer_seq=seq, superseded_at__isnull=True)
    assert Decision.objects.get().evaluation_id == stored.pk


def test_deleted_inspection_or_claim_fails(ctx: Ctx, customer: Customer) -> None:
    tech, ins = _setup(ctx, customer)
    seq = _finish(tech, ins)
    Claim.all_objects.update(deleted_at=timezone.now())
    gone = _submit(tech, ins, seq, "a")
    assert gone.json()["error"]["code"] == "InspectionDeleted"
    Claim.all_objects.update(deleted_at=None)
    Inspection.objects.update(deleted_at=timezone.now())
    gone = _submit(tech, ins, seq, "b")
    assert gone.json()["error"]["code"] == "InspectionDeleted"
    assert Decision.objects.count() == 0 and Claim.objects.get().status == "gathering_evidence"


def test_replay_returns_the_stored_response_once(ctx: Ctx, customer: Customer) -> None:
    tech, ins = _setup(ctx, customer)
    seq = _finish(tech, ins)
    first = _submit(tech, ins, seq, "same")
    second = _submit(tech, ins, seq, "same")
    assert first.json() == second.json() and second.status_code == 200
    assert Decision.objects.count() == 1
    assert AuditEntry.objects.filter(command="inspection.submit", target_type="claim").count() == 1
    assert IdempotencyRecord.objects.filter(command="inspection.submit").count() == 1


def test_the_database_allows_one_decision_per_claim(ctx: Ctx, customer: Customer) -> None:
    tech, ins = _setup(ctx, customer)
    _submit(tech, ins, _finish(tech, ins))
    decision = Decision.objects.get()
    with pytest.raises(IntegrityError), transaction.atomic():
        Decision.objects.create(
            claim=decision.claim,
            evaluation=decision.evaluation,
            outcome="repair",
            decided_by="admin",
        )


def test_a_decision_race_is_reported_as_duplicate_and_changes_nothing(
    ctx: Ctx, customer: Customer
) -> None:
    tech, ins = _setup(ctx, customer)
    seq = _finish(tech, ins)
    evaluation = Evaluation.objects.get(superseded_at__isnull=True)
    Decision.objects.create(
        claim=Claim.objects.get(),
        evaluation=evaluation,
        outcome="reject",
        decided_by="engine_on_submit",
    )
    audits = AuditEntry.objects.count()
    res = _submit(tech, ins, seq)
    assert (res.status_code, res.json()["error"]["code"]) == (409, "Duplicate")
    assert Claim.objects.get().status == "gathering_evidence"
    assert Inspection.objects.filter(deleted_at__isnull=False).count() == 0
    assert AuditEntry.objects.count() == audits


def test_wrong_principals_are_refused(ctx: Ctx, customer: Customer) -> None:
    tech, ins = _setup(ctx, customer)
    seq = _finish(tech, ins)
    assert _submit(_tech("t2"), ins, seq, "a").status_code == 403
    assert _submit(ctx.client, ins, seq, "b").status_code == 403
    assert _submit(Client(), ins, seq, "c").status_code == 401
    assert Decision.objects.count() == 0 and Claim.objects.get().status == "gathering_evidence"


def test_nothing_can_change_after_submit(ctx: Ctx, customer: Customer) -> None:
    tech, ins = _setup(ctx, customer)
    seq = _finish(tech, ins)
    claim = str(Claim.objects.get().pk)
    assert _submit(tech, ins, seq).status_code == 200
    answer = Answer.objects.filter(superseded_at__isnull=True).first()
    assert answer is not None
    assert _answer(tech, ins, "q1", True, seq, "x1").json()["error"]["code"] == "InspectionClosed"
    edit = _edit(tech, ins, answer.pk, True, seq, "x2")
    assert edit.json()["error"]["code"] == "InspectionClosed"
    assert _start(tech, claim, "x3").status_code == 422
    assert tech.delete(f"/api/claims/{claim}", headers={"Idempotency-Key": "x4"}).status_code == 422
    photo = tech.post(
        f"/api/claims/{claim}/photo",
        {"photo_id": "1"},
        content_type="application/json",
        headers={"Idempotency-Key": "x5"},
    )
    assert photo.status_code == 422
    state = _state(tech, ins)
    assert state["editable"] is False
    assert Decision.objects.count() == 1 and Inspection.objects.count() == 1
    assert Answer.objects.filter(superseded_at__isnull=True).count() == 2


def test_a_form_inspection_completes_and_submits_with_no_network_to_the_ai_service(
    ctx: Ctx, customer: Customer, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Story 6.6: the Questions path never needs the AI service, so it works with it stopped."""
    import socket

    real = socket.socket.connect

    def only_local_database(self: socket.socket, address: Any) -> Any:
        host = address[0] if isinstance(address, tuple) else ""
        if host not in ("127.0.0.1", "::1", "localhost", "db", "postgres"):
            raise ConnectionRefusedError(f"unexpected outbound connection to {address}")
        return real(self, address)

    monkeypatch.setattr(socket.socket, "connect", only_local_database)
    tech, ins = _setup(ctx, customer)
    seq = _finish(tech, ins)
    response = _submit(tech, ins, seq, "no-ai")
    assert response.status_code == 200, response.content
    assert response.json()["result"]["status"] == "decided"
