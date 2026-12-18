"""Chat and form give the same result (Story 6.7): same Questions, same Evaluation, same submit."""

from typing import Any

import pytest
from django.test import Client

from claims.models import Answer, Claim, Decision, Evaluation, Inspection, Proposal
from commands.models import AuditEntry
from customers.models import Customer
from engine import And, InRange, Not, Outcome, Rule, RuleSet
from policies.models import PolicyVersion
from tests.test_answers import CLAUSE, _answer, _interval, _rule_set, _state
from tests.test_approve import ctx  # noqa: F401
from tests.test_claims import _active, _admit, _body, _tech, customer  # noqa: F401
from tests.test_clauses import _storage, admin  # noqa: F401
from tests.test_inspections import _start
from tests.test_proposals import TOKEN, _confirm, _propose
from tests.test_rules_authoring import Ctx
from tests.test_submit import _submit

pytestmark = pytest.mark.django_db
# ruff: noqa: F811

FACT = {"q1": "swollen", "q2": "volts"}


def _gap_policy() -> RuleSet:
    """12.0-14.0 rejects, 14.1-16.0 repairs; 14.05 V matches no rule."""
    base = _rule_set()
    no = Not(operand=base.rules[0].condition)
    reject = Rule(
        id="r2",
        condition=And(operands=(no, InRange(fact_id="volts", interval=_interval("12.0", "14.0")))),
        outcome=Outcome.REJECT,
        source_clause=CLAUSE,
    )
    repair = Rule(
        id="r3",
        condition=And(operands=(no, InRange(fact_id="volts", interval=_interval("14.1", "16.0")))),
        outcome=Outcome.REPAIR,
        source_clause=CLAUSE,
    )
    return base.model_copy(update={"rules": (base.rules[0], reject, repair)})


_WORLD: dict[int, Any] = {}


@pytest.fixture(autouse=True)
def _fresh_world() -> None:
    """The cache is keyed by `id(ctx)`, which Python reuses; never carry it between tests."""
    _WORLD.clear()


def _world(ctx: Ctx) -> Any:
    """The active policy and its brand and battery type, built once per test."""
    if id(ctx) not in _WORLD:
        _WORLD.clear()
        _WORLD[id(ctx)] = _active(ctx)
    return _WORLD[id(ctx)]


def _claim_and_inspection(
    ctx: Ctx, customer: Customer, tech: Client, mode: str, serial: str
) -> tuple[str, str]:
    brand, kind = _world(ctx)
    claim = str(
        _admit(tech, _body(brand, kind, customer, serial_number=serial), serial).json()["result"][
            "id"
        ]
    )
    PolicyVersion.objects.update(rule_set=_gap_policy().model_dump(mode="json"))
    started = _start(tech, claim, f"s-{serial}", mode)
    assert started.status_code == 200, started.content
    inspection = str(started.json()["result"]["id"])
    return claim, inspection


def _form_step(tech: Client, inspection: str, question: str, value: Any, seq: int) -> None:
    assert _answer(tech, inspection, question, value, seq, f"f{seq}").status_code == 200


def _chat_step(
    tech: Client, inspection: str, user: str, question: str, value: Any, seq: int
) -> None:
    proposed = _propose(inspection, FACT[question], value, seq, user, key=f"p{seq}")
    assert proposed.status_code == 200, proposed.content
    result = proposed.json()["result"]
    assert (
        _confirm(tech, result["id"], result["normalized_value_hash"], f"c{seq}").status_code == 200
    )


def _shape(after: Any) -> str:
    """The audited change without the ids that differ between two claims."""
    return str({k: v for k, v in (after or {}).items() if not k.endswith("_id")})


def _run(ctx: Ctx, customer: Customer, mode: str, script: list[tuple[str, Any]]) -> dict[str, Any]:
    """Drive one attempt to the end of the script; return everything that must match."""
    tech = _tech(f"t-{mode}")
    claim, inspection = _claim_and_inspection(ctx, customer, tech, mode, f"SN-{mode}")
    user = str(Claim.objects.get(pk=claim).owner_id)
    asked = [_state(tech, inspection)["current"]["id"]]
    for seq, (question, value) in enumerate(script):
        assert asked[-1] == question
        if mode == "form":
            _form_step(tech, inspection, question, value, seq)
        else:
            _chat_step(tech, inspection, user, question, value, seq)
        current = _state(tech, inspection)["current"]
        asked.append(current["id"] if current else None)
    evaluation = Evaluation.objects.get(inspection_id=inspection, superseded_at__isnull=True)
    submitted = _submit(tech, inspection, len(script), f"sub-{mode}")
    assert submitted.status_code == 200, submitted.content
    decisions = [
        str(pk) for pk in Decision.objects.filter(claim_id=claim).values_list("pk", flat=True)
    ]
    rows = AuditEntry.objects.filter(
        command="inspection.submit",
        target_type__in=["claim", "decision"],
        target_id__in=[claim, *decisions],
    )
    result = submitted.json()["result"]
    return {
        "asked": asked,
        "answers": list(
            Answer.objects.filter(inspection_id=inspection)
            .order_by("seq")
            .values_list("fact_id", "value", "seq")
        ),
        "evaluation": (evaluation.kind, evaluation.outcome, evaluation.clause, evaluation.detail),
        "result": (result["status"], result["outcome"]),
        "decision": list(
            Decision.objects.filter(claim_id=claim).values_list("outcome", "decided_by", "reason")
        ),
        "audit": sorted((r.target_type, str(r.before), _shape(r.after)) for r in rows),
        "status": Claim.objects.get(pk=claim).status,
    }


SCRIPTS: dict[str, list[tuple[str, Any]]] = {
    "reject": [("q1", False), ("q2", "12.5")],
    "replace": [("q1", True)],
    "gap": [("q1", False), ("q2", "14.05")],
}


@pytest.mark.parametrize("name", sorted(SCRIPTS))
def test_the_same_answers_give_the_same_questions_evaluation_and_submit(
    ctx: Ctx, customer: Customer, name: str
) -> None:
    form = _run(ctx, customer, "form", SCRIPTS[name])
    chat = _run(ctx, customer, "chat", SCRIPTS[name])
    assert chat == form, f"chat and form differ for {name}"


def test_the_gap_case_escalates_in_chat_and_waits_for_an_admin(
    ctx: Ctx, customer: Customer
) -> None:
    chat = _run(ctx, customer, "chat", SCRIPTS["gap"])
    assert Proposal.objects.filter(confirmed_at__isnull=False).count() == 2
    assert chat["evaluation"][0] == "escalation"
    assert chat["status"] == "awaiting_admin_decision" and chat["decision"] == []


def test_a_wrong_proposal_that_is_never_confirmed_changes_nothing(
    ctx: Ctx, customer: Customer
) -> None:
    tech = _tech("t1")
    claim, inspection = _claim_and_inspection(ctx, customer, tech, "chat", "SN-1")
    user = str(Claim.objects.get(pk=claim).owner_id)
    before = Evaluation.objects.filter(inspection_id=inspection).values_list(
        "pk", "answer_seq", "kind"
    )
    assert _propose(inspection, "swollen", True, 0, user).status_code == 200
    assert Answer.objects.count() == 0 and Inspection.objects.get(pk=inspection).answer_seq == 0
    assert list(before) == list(
        Evaluation.objects.filter(inspection_id=inspection).values_list("pk", "answer_seq", "kind")
    )


def test_a_value_outside_the_range_is_stopped_before_a_proposal_exists(
    ctx: Ctx, customer: Customer
) -> None:
    tech = _tech("t1")
    claim, inspection = _claim_and_inspection(ctx, customer, tech, "chat", "SN-1")
    user = str(Claim.objects.get(pk=claim).owner_id)
    _chat_step(tech, inspection, user, "q1", False, 0)
    response = _propose(inspection, "volts", "99", 1, user, key="p-range")
    assert (response.status_code, response.json()["error"]["code"]) == (422, "Validation")
    assert Proposal.objects.filter(fact_id="volts").count() == 0 and Answer.objects.count() == 1


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        (
            "post",
            "/api/inspections/{i}/answers",
            {"question_id": "q1", "value": True, "expected_answer_seq": 0},
        ),
        ("post", "/api/inspections/{i}/submit", {"expected_answer_seq": 0}),
        ("post", "/api/inspections/{i}/chat-token", {}),
    ],
)
def test_the_service_principal_cannot_run_commands_outside_proposing(
    ctx: Ctx, customer: Customer, method: str, path: str, body: dict[str, Any]
) -> None:
    tech = _tech("t1")
    claim, inspection = _claim_and_inspection(ctx, customer, tech, "chat", "SN-1")
    user = str(Claim.objects.get(pk=claim).owner_id)
    audit = AuditEntry.objects.count()
    response = getattr(Client(), method)(
        path.format(i=inspection),
        body,
        content_type="application/json",
        headers={"Idempotency-Key": "svc", "Authorization": TOKEN, "X-On-Behalf-Of": user},
    )
    assert response.status_code in (401, 403), response.content
    assert Answer.objects.count() == 0 and Decision.objects.count() == 0
    assert Claim.objects.get(pk=claim).status == "gathering_evidence"
    assert AuditEntry.objects.count() == audit
