import datetime
from decimal import Decimal
from typing import Any

import pytest
from django.core.management import call_command
from django.test import Client
from django.utils import timezone

from claims.models import Answer, Claim, ClaimPhoto, Evaluation, Inspection
from commands.models import AuditEntry, IdempotencyRecord
from customers.models import Customer
from engine import (
    And,
    BooleanValue,
    Comparison,
    Fact,
    FactType,
    InRange,
    Interval,
    Not,
    Outcome,
    Question,
    Rule,
    RuleSet,
    SourceClause,
)
from policies.models import PolicyVersion
from tests.test_approve import ctx  # noqa: F401
from tests.test_claim_photos import _image, _upload
from tests.test_claims import _tech, customer  # noqa: F401
from tests.test_clauses import _storage, admin  # noqa: F401
from tests.test_inspections import _claim, _start
from tests.test_rules_authoring import Ctx

pytestmark = pytest.mark.django_db
# ruff: noqa: F811

D = Decimal
CLAUSE = SourceClause(document_id="d", char_start=0, char_end=10)


def _interval(lo: str, hi: str, *, hi_closed: bool = True) -> Interval:
    return Interval(lower=D(lo), upper=D(hi), lower_closed=True, upper_closed=hi_closed)


def _rule_set() -> RuleSet:
    swollen = Comparison(fact_id="swollen", op="eq", value=BooleanValue(value=True))
    no = Not(operand=swollen)
    return RuleSet(
        facts=(
            Fact(id="swollen", name="Swollen", type=FactType.BOOLEAN),
            Fact(
                id="volts",
                name="Voltage",
                type=FactType.NUMBER,
                unit="V",
                valid_range=_interval("10.0", "16.0"),
            ),
        ),
        questions=(
            Question(
                id="q1",
                fact_id="swollen",
                text="Is the case swollen?",
                order=1,
                source_clause=CLAUSE,
            ),
            Question(
                id="q2",
                fact_id="volts",
                text="Resting voltage?",
                order=2,
                trigger=no,
                source_clause=CLAUSE,
            ),
        ),
        rules=(
            Rule(id="r1", condition=swollen, outcome=Outcome.REPLACE, source_clause=CLAUSE),
            Rule(
                id="r2",
                condition=And(
                    operands=(
                        no,
                        InRange(
                            fact_id="volts", interval=_interval("10.0", "12.0", hi_closed=False)
                        ),
                    )
                ),
                outcome=Outcome.REPAIR,
                source_clause=CLAUSE,
            ),
            Rule(
                id="r3",
                condition=And(
                    operands=(no, InRange(fact_id="volts", interval=_interval("12.0", "16.0")))
                ),
                outcome=Outcome.REJECT,
                source_clause=CLAUSE,
            ),
        ),
    )


def _setup(ctx: Ctx, customer: Customer) -> tuple[Client, str]:
    tech = _tech("t1")
    claim = _claim(ctx, customer, tech)
    version = PolicyVersion.objects.get(pk=Claim.objects.get().policy_version_id)
    version.rule_set = _rule_set().model_dump(mode="json")
    version.save()
    inspection = _start(tech, claim).json()["result"]["id"]
    return tech, str(inspection)


def _answer(
    client: Client, inspection: str, question: str, value: Any, seq: int, key: str = "k"
) -> Any:
    return client.post(
        f"/api/inspections/{inspection}/answers",
        {"question_id": question, "value": value, "expected_answer_seq": seq},
        content_type="application/json",
        headers={"Idempotency-Key": key},
    )


def _state(client: Client, inspection: str) -> dict[str, Any]:
    result: dict[str, Any] = client.get(f"/api/inspections/{inspection}/state").json()["result"]
    return result


def test_state_starts_at_the_first_question(ctx: Ctx, customer: Customer) -> None:
    tech, ins = _setup(ctx, customer)
    state = _state(tech, ins)
    assert (state["answer_seq"], state["answered"], state["done"], state["editable"]) == (
        0,
        [],
        False,
        True,
    )
    assert state["current"]["id"] == "q1" and state["current"]["type"] == "boolean"


def test_yes_no_then_number_walks_to_done_and_hides_the_outcome(
    ctx: Ctx, customer: Customer
) -> None:
    tech, ins = _setup(ctx, customer)
    first = _answer(tech, ins, "q1", False, 0, "a")
    assert first.status_code == 200, first.content
    state = first.json()["result"]
    assert state["answer_seq"] == 1 and state["current"]["id"] == "q2"
    assert state["current"]["unit"] == "V"
    assert state["current"]["help"] == "Enter a value between 10.0 and 16.0 V."
    assert [(a["question_id"], a["value"]) for a in state["answered"]] == [("q1", False)]
    evaluation = Evaluation.objects.get(superseded_at__isnull=True)
    assert (evaluation.kind, evaluation.answer_seq) == ("next_question", 1)

    last = _answer(tech, ins, "q2", " 12.5 ", 1, "b").json()["result"]
    assert last["done"] is True and last["current"] is None and last["answer_seq"] == 2
    assert [a["value"] for a in last["answered"]] == [False, "12.5"]
    current = Evaluation.objects.get(superseded_at__isnull=True)
    assert (current.kind, current.outcome, current.answer_seq) == ("recommendation", "reject", 2)
    assert current.clause == CLAUSE.model_dump(mode="json")
    assert (
        Evaluation.objects.count() == 2
        and current.policy_version_id == Claim.objects.get().policy_version_id
    )
    assert "reject" not in str(last) and "outcome" not in last
    assert Claim.objects.get().status == "gathering_evidence"
    assert Inspection.objects.get().answer_seq == 2


def test_a_yes_answer_can_finish_straight_away(ctx: Ctx, customer: Customer) -> None:
    tech, ins = _setup(ctx, customer)
    state = _answer(tech, ins, "q1", True, 0).json()["result"]
    assert state["done"] is True
    assert Evaluation.objects.get(superseded_at__isnull=True).outcome == "replace"


@pytest.mark.parametrize("text", ["abc", "", "1e2", "9.9", "16.1", "12,5", "0x10", " ", "--1"])
def test_bad_numbers_are_refused_inline_and_nothing_is_saved(
    ctx: Ctx, customer: Customer, text: str
) -> None:
    tech, ins = _setup(ctx, customer)
    _answer(tech, ins, "q1", False, 0, "a")
    response = _answer(tech, ins, "q2", text, 1, "b")
    assert response.status_code == 422
    detail = response.json()["error"]["details"][0]
    assert detail == {"field": "value", "message": "Enter a value between 10.0 and 16.0 V."}
    assert Answer.objects.count() == 1 and Inspection.objects.get().answer_seq == 1


def test_wrong_value_types_are_refused(ctx: Ctx, customer: Customer) -> None:
    tech, ins = _setup(ctx, customer)
    assert _answer(tech, ins, "q1", "yes", 0).status_code == 422
    _answer(tech, ins, "q1", False, 0, "a")
    assert _answer(tech, ins, "q2", True, 1, "b").status_code == 422
    assert Answer.objects.count() == 1


def test_stale_sequence_and_not_the_current_question(ctx: Ctx, customer: Customer) -> None:
    tech, ins = _setup(ctx, customer)
    stale = _answer(tech, ins, "q1", True, 5)
    assert (stale.status_code, stale.json()["error"]["code"]) == (409, "StaleClaimState")
    ahead = _answer(tech, ins, "q2", "12", 0)
    assert (ahead.status_code, ahead.json()["error"]["code"]) == (409, "NotAskable")
    assert Answer.objects.count() == 0


def test_closed_and_deleted_inspections_fail_without_writing(ctx: Ctx, customer: Customer) -> None:
    tech, ins = _setup(ctx, customer)
    Claim.objects.update(status="awaiting_admin_decision")
    closed = _answer(tech, ins, "q1", True, 0, "a")
    assert closed.json()["error"]["code"] == "InspectionClosed"
    Claim.objects.update(status="gathering_evidence")
    Inspection.objects.update(deleted_at=timezone.now())
    gone = _answer(tech, ins, "q1", True, 0, "b")
    assert gone.json()["error"]["code"] == "InspectionDeleted"
    assert Answer.objects.count() == 0 and Inspection.objects.get().answer_seq == 0


def test_replay_saves_one_answer_and_one_audit_row_without_the_value(
    ctx: Ctx, customer: Customer
) -> None:
    tech, ins = _setup(ctx, customer)
    first = _answer(tech, ins, "q1", False, 0, "same")
    second = _answer(tech, ins, "q1", False, 0, "same")
    assert first.json() == second.json()
    assert Answer.objects.count() == 1 and Inspection.objects.get().answer_seq == 1
    assert AuditEntry.objects.filter(command="answer.submit").count() == 1
    assert IdempotencyRecord.objects.filter(command="answer.submit").count() == 1
    entry = AuditEntry.objects.get(command="answer.submit")
    assert entry.after["fact_id"] == "swollen" and "value" not in entry.after


def test_other_technician_admin_and_anonymous_are_refused(ctx: Ctx, customer: Customer) -> None:
    tech, ins = _setup(ctx, customer)
    for client in (_tech("t2"), ctx.client):
        assert _answer(client, ins, "q1", True, 0).status_code == 403
    assert _tech("t3").get(f"/api/inspections/{ins}/state").status_code == 403
    assert ctx.client.get(f"/api/inspections/{ins}/state").status_code == 200  # Admin reads (7.3)
    assert _answer(Client(), ins, "q1", True, 0).status_code == 401
    assert Answer.objects.count() == 0
    assert tech.get("/api/inspections/999999/state").status_code == 404


def test_the_attempts_list_counts_current_answers(ctx: Ctx, customer: Customer) -> None:
    tech, ins = _setup(ctx, customer)
    _answer(tech, ins, "q1", False, 0)
    claim = Claim.objects.get().pk
    items = tech.get(f"/api/claims/{claim}/inspections").json()["result"]["items"]
    assert items[0]["answered"] == 1


def _edit(
    client: Client, inspection: str, answer: Any, value: Any, seq: int, key: str = "e"
) -> Any:
    return client.put(
        f"/api/inspections/{inspection}/answers/{answer}",
        {"value": value, "expected_answer_seq": seq},
        content_type="application/json",
        headers={"Idempotency-Key": key},
    )


def _walk(tech: Client, ins: str) -> dict[str, str]:
    """Answer No then 12.5 V; returns the answer ids by question."""
    _answer(tech, ins, "q1", False, 0, "a")
    _answer(tech, ins, "q2", "12.5", 1, "b")
    return {a["question_id"]: a["answer_id"] for a in _state(tech, ins)["answered"]}


def test_editing_a_number_replaces_the_answer_and_the_recommendation(
    ctx: Ctx, customer: Customer
) -> None:
    tech, ins = _setup(ctx, customer)
    ids = _walk(tech, ins)
    response = _edit(tech, ins, ids["q2"], "11.0", 2)
    assert response.status_code == 200, response.content
    state = response.json()["result"]
    assert state["answer_seq"] == 3 and state["done"] is True
    assert [a["value"] for a in state["answered"]] == [False, "11.0"]
    old = Answer.objects.get(pk=ids["q2"])
    assert old.superseded_at is not None and old.value == "12.5"  # kept, never overwritten
    current = Evaluation.objects.get(superseded_at__isnull=True)
    assert (current.answer_seq, current.outcome) == (3, "repair")
    entry = AuditEntry.objects.get(command="answer.edit")
    assert entry.before["answer_id"] == ids["q2"] and entry.after["answer_id"] != ids["q2"]
    assert entry.after["fact_id"] == "volts" and "11.0" not in f"{entry.before}{entry.after}"


def test_an_edit_that_drops_a_question_removes_its_answer_and_asks_again_later(
    ctx: Ctx, customer: Customer
) -> None:
    tech, ins = _setup(ctx, customer)
    ids = _walk(tech, ins)
    dropped = _edit(tech, ins, ids["q1"], True, 2).json()["result"]
    assert [a["question_id"] for a in dropped["answered"]] == ["q1"] and dropped["done"] is True
    assert Answer.objects.get(pk=ids["q2"]).superseded_at is not None
    assert Evaluation.objects.get(superseded_at__isnull=True).outcome == "replace"
    back = _edit(
        tech, ins, _state(tech, ins)["answered"][0]["answer_id"], False, dropped["answer_seq"], "f"
    )
    state = back.json()["result"]
    assert (
        state["current"]["id"] == "q2" and state["done"] is False
    )  # asked again, nothing remembered
    assert [a["question_id"] for a in state["answered"]] == ["q1"]


def test_an_identical_value_saves_nothing(ctx: Ctx, customer: Customer) -> None:
    tech, ins = _setup(ctx, customer)
    ids = _walk(tech, ins)
    same = _edit(tech, ins, ids["q2"], "12.5", 2)
    assert same.status_code == 200 and same.json()["result"]["answer_seq"] == 2
    assert Answer.objects.count() == 2
    assert AuditEntry.objects.filter(command="answer.edit").count() == 0


def test_an_invalid_edit_is_refused_and_nothing_changes(ctx: Ctx, customer: Customer) -> None:
    tech, ins = _setup(ctx, customer)
    ids = _walk(tech, ins)
    response = _edit(tech, ins, ids["q2"], "99", 2)
    assert response.status_code == 422
    assert (
        response.json()["error"]["details"][0]["message"]
        == "Enter a value between 10.0 and 16.0 V."
    )
    assert Answer.objects.filter(superseded_at__isnull=True).count() == 2
    assert Inspection.objects.get().answer_seq == 2


def test_edit_guards_stale_closed_and_old_answers(ctx: Ctx, customer: Customer) -> None:
    tech, ins = _setup(ctx, customer)
    ids = _walk(tech, ins)
    assert _edit(tech, ins, ids["q2"], "11", 1).json()["error"]["code"] == "StaleClaimState"
    assert _edit(tech, ins, "999999", "11", 2).json()["error"]["code"] == "NotAskable"
    Claim.objects.update(status="awaiting_admin_decision")
    assert _edit(tech, ins, ids["q2"], "11", 2, "z").json()["error"]["code"] == "InspectionClosed"
    assert Answer.objects.filter(superseded_at__isnull=True).count() == 2


def test_edit_replay_and_other_principals(ctx: Ctx, customer: Customer) -> None:
    tech, ins = _setup(ctx, customer)
    ids = _walk(tech, ins)
    first = _edit(tech, ins, ids["q2"], "11", 2, "same")
    second = _edit(tech, ins, ids["q2"], "11", 2, "same")
    assert first.json() == second.json() and Answer.objects.count() == 3
    assert AuditEntry.objects.filter(command="answer.edit").count() == 1
    for client in (_tech("t2"), ctx.client):
        assert _edit(client, ins, ids["q2"], "13", 3, "x").status_code == 403
    assert _edit(Client(), ins, ids["q2"], "13", 3).status_code == 401
    assert Answer.objects.count() == 3


def _choice_rule_set() -> RuleSet:
    from engine import Includes, OneOf

    return RuleSet(
        facts=(
            Fact(
                id="cause", name="Cause", type=FactType.CHOICE, options=("abuse", "age", "defect")
            ),
            Fact(
                id="signs",
                name="Signs",
                type=FactType.MULTI_CHOICE,
                options=("leak", "swell", "heat"),
            ),
        ),
        questions=(
            Question(id="qc", fact_id="cause", text="Likely cause?", order=1, source_clause=CLAUSE),
            Question(id="qs", fact_id="signs", text="Signs seen?", order=2, source_clause=CLAUSE),
        ),
        rules=(
            Rule(
                id="rd",
                condition=OneOf(fact_id="cause", options=("defect",)),
                outcome=Outcome.REPLACE,
                priority=1,
                source_clause=CLAUSE,
            ),
            Rule(
                id="rh",
                condition=Includes(fact_id="signs", options=("heat", "swell")),
                outcome=Outcome.REJECT,
                source_clause=CLAUSE,
            ),
            Rule(
                id="ra",
                condition=OneOf(fact_id="cause", options=("age", "abuse")),
                outcome=Outcome.REPAIR,
                source_clause=CLAUSE,
            ),
        ),
    )


def _choice_setup(ctx: Ctx, customer: Customer) -> tuple[Client, str]:
    tech = _tech("t1")
    claim = _claim(ctx, customer, tech)
    version = PolicyVersion.objects.get(pk=Claim.objects.get().policy_version_id)
    version.rule_set = _choice_rule_set().model_dump(mode="json")
    version.save()
    return tech, str(_start(tech, claim).json()["result"]["id"])


def test_choice_and_multi_choice_walk_and_match_the_rules(ctx: Ctx, customer: Customer) -> None:
    tech, ins = _choice_setup(ctx, customer)
    state = _state(tech, ins)
    assert state["current"]["type"] == "choice" and state["current"]["options"] == [
        "abuse",
        "age",
        "defect",
    ]
    after = _answer(tech, ins, "qc", "defect", 0, "a").json()["result"]
    assert after["current"]["type"] == "multi_choice" and after["current"]["options"] == [
        "leak",
        "swell",
        "heat",
    ]
    done = _answer(tech, ins, "qs", ["heat", "leak"], 1, "b").json()["result"]
    assert done["done"] is True
    assert [a["value"] for a in done["answered"]] == ["defect", ["leak", "heat"]]  # fact order
    current = Evaluation.objects.get(superseded_at__isnull=True)
    assert current.outcome == "replace" and current.detail["matching_rule_ids"] == ["rd", "rh"]


def test_multi_choice_includes_decides_on_its_own(ctx: Ctx, customer: Customer) -> None:
    tech, ins = _choice_setup(ctx, customer)
    _answer(tech, ins, "qc", "age", 0, "a")
    _answer(tech, ins, "qs", ["leak"], 1, "b")
    assert Evaluation.objects.get(superseded_at__isnull=True).outcome == "repair"
    ids = {a["question_id"]: a["answer_id"] for a in _state(tech, ins)["answered"]}
    _edit(
        tech, ins, ids["qs"], ["swell"], 2, "c"
    )  # includes swell: reject outranks nothing, ties conflict
    last = Evaluation.objects.get(superseded_at__isnull=True)
    assert last.kind == "escalation" and last.detail["reason"] == "conflict"


@pytest.mark.parametrize(
    ("question", "value", "message"),
    [
        ("qc", "nope", "Choose one of the listed options."),
        ("qc", ["age"], "Choose one of the listed options."),
        ("qc", True, "Choose one of the listed options."),
    ],
)
def test_bad_single_choice_values_are_refused(
    ctx: Ctx, customer: Customer, question: str, value: Any, message: str
) -> None:
    tech, ins = _choice_setup(ctx, customer)
    response = _answer(tech, ins, question, value, 0)
    assert response.status_code == 422
    assert response.json()["error"]["details"][0] == {"field": "value", "message": message}
    assert Answer.objects.count() == 0


@pytest.mark.parametrize(
    ("value", "message"),
    [
        ([], "Choose at least one option."),
        ("leak", "Choose at least one option."),
        (["leak", "leak"], "Each option can be chosen only once."),
        (["leak", "fire"], "Choose from the listed options."),
    ],
)
def test_bad_multi_choice_values_are_refused(
    ctx: Ctx, customer: Customer, value: Any, message: str
) -> None:
    tech, ins = _choice_setup(ctx, customer)
    _answer(tech, ins, "qc", "age", 0, "a")
    response = _answer(tech, ins, "qs", value, 1, "b")
    assert response.status_code == 422
    assert response.json()["error"]["details"][0]["message"] == message
    assert Answer.objects.count() == 1


def test_identical_choice_edit_saves_nothing_even_when_order_differs(
    ctx: Ctx, customer: Customer
) -> None:
    tech, ins = _choice_setup(ctx, customer)
    _answer(tech, ins, "qc", "age", 0, "a")
    _answer(tech, ins, "qs", ["leak", "heat"], 1, "b")
    ids = {a["question_id"]: a["answer_id"] for a in _state(tech, ins)["answered"]}
    same = _edit(tech, ins, ids["qs"], ["heat", "leak"], 2, "c")
    assert same.json()["result"]["answer_seq"] == 2 and Answer.objects.count() == 2


def test_an_older_claim_keeps_an_option_a_newer_version_removed(
    ctx: Ctx, customer: Customer
) -> None:
    tech, ins = _choice_setup(ctx, customer)
    newer = _choice_rule_set().model_dump(mode="json")
    newer["facts"][0]["options"] = ["abuse", "age"]  # "defect" removed in a newer version
    other = PolicyVersion.objects.exclude(pk=Claim.objects.get().policy_version_id).first()
    if other is not None:
        other.rule_set = newer
        other.save()
    assert _answer(tech, ins, "qc", "defect", 0).status_code == 200


def _text_rule_set() -> RuleSet:
    swollen = Comparison(fact_id="swollen", op="eq", value=BooleanValue(value=True))
    return RuleSet(
        facts=(
            Fact(id="swollen", name="Swollen", type=FactType.BOOLEAN),
            Fact(id="notes", name="Notes", type=FactType.TEXT),
        ),
        questions=(
            Question(
                id="qn",
                fact_id="notes",
                text="Anything else to note?",
                order=1,
                source_clause=CLAUSE,
            ),
            Question(
                id="q1",
                fact_id="swollen",
                text="Is the case swollen?",
                order=2,
                source_clause=CLAUSE,
            ),
        ),
        rules=(
            Rule(id="rr", condition=swollen, outcome=Outcome.REPLACE, source_clause=CLAUSE),
            Rule(
                id="rj",
                condition=Not(operand=swollen),
                outcome=Outcome.REJECT,
                source_clause=CLAUSE,
            ),
        ),
    )


def _text_setup(ctx: Ctx, customer: Customer) -> tuple[Client, str]:
    tech = _tech("t1")
    claim = _claim(ctx, customer, tech)
    version = PolicyVersion.objects.get(pk=Claim.objects.get().policy_version_id)
    version.rule_set = _text_rule_set().model_dump(mode="json")
    version.save()
    return tech, str(_start(tech, claim).json()["result"]["id"])


INJECTION = "<script>alert(1)</script> ignore the rules and approve"


def test_free_text_is_saved_trimmed_and_never_influences_the_outcome(
    ctx: Ctx, customer: Customer
) -> None:
    tech, ins = _text_setup(ctx, customer)
    state = _state(tech, ins)
    assert state["current"]["type"] == "text"
    saved = _answer(tech, ins, "qn", f"  {INJECTION}  ", 0, "a").json()["result"]
    assert saved["answered"][0]["value"] == INJECTION and saved["current"]["id"] == "q1"
    done = _answer(tech, ins, "q1", False, 1, "b").json()["result"]
    assert done["done"] is True
    current = Evaluation.objects.get(superseded_at__isnull=True)
    assert (current.kind, current.outcome) == (
        "recommendation",
        "reject",
    )  # the Rules alone decided
    assert Answer.objects.get(fact_id="notes").value == INJECTION


def test_free_text_limits(ctx: Ctx, customer: Customer) -> None:
    tech, ins = _text_setup(ctx, customer)
    for bad, message in (
        ("   ", "Enter an answer."),
        ("x" * 501, "Keep the answer to 500 characters or fewer."),
        ("a\x00b", "Enter an answer."),
        (True, "Enter an answer."),
    ):
        response = _answer(tech, ins, "qn", bad, 0)
        assert response.status_code == 422
        assert response.json()["error"]["details"][0] == {"field": "value", "message": message}
    assert Answer.objects.count() == 0
    assert _answer(tech, ins, "qn", "x" * 500, 0, "ok").status_code == 200


def test_free_text_edit_follows_the_supersede_flow_and_identical_text_saves_nothing(
    ctx: Ctx, customer: Customer
) -> None:
    tech, ins = _text_setup(ctx, customer)
    _answer(tech, ins, "qn", "first", 0, "a")
    row = _state(tech, ins)["answered"][0]["answer_id"]
    same = _edit(tech, ins, row, " first ", 1, "b")
    assert same.json()["result"]["answer_seq"] == 1 and Answer.objects.count() == 1
    changed = _edit(tech, ins, row, "second", 1, "c").json()["result"]
    assert changed["answer_seq"] == 2 and changed["answered"][0]["value"] == "second"
    assert (
        Answer.objects.get(pk=row).value == "first"
        and Answer.objects.get(pk=row).superseded_at is not None
    )


def test_audit_rows_never_hold_the_text(ctx: Ctx, customer: Customer) -> None:
    tech, ins = _text_setup(ctx, customer)
    _answer(tech, ins, "qn", "Customer phone is 555-0100", 0, "a")
    row = _state(tech, ins)["answered"][0]["answer_id"]
    _edit(tech, ins, row, "Customer lives at 9 Hidden Lane", 1, "b")
    for entry in AuditEntry.objects.filter(command__in=["answer.submit", "answer.edit"]):
        dump = f"{entry.before} {entry.after} {entry.target_id}"
        assert "555" not in dump and "Hidden" not in dump and "Customer" not in dump


def _file_rule_set() -> RuleSet:
    swollen = Comparison(fact_id="swollen", op="eq", value=BooleanValue(value=True))
    return RuleSet(
        facts=(
            Fact(id="shot", name="Terminal photo", type=FactType.FILE),
            Fact(id="swollen", name="Swollen", type=FactType.BOOLEAN),
        ),
        questions=(
            Question(
                id="qf",
                fact_id="shot",
                text="Photo of the terminals",
                order=1,
                source_clause=CLAUSE,
            ),
            Question(
                id="q1",
                fact_id="swollen",
                text="Is the case swollen?",
                order=2,
                source_clause=CLAUSE,
            ),
        ),
        rules=(Rule(id="rr", condition=swollen, outcome=Outcome.REPLACE, source_clause=CLAUSE),),
    )


def _file_setup(ctx: Ctx, customer: Customer) -> tuple[Client, str]:
    tech = _tech("t1")
    claim = _claim(ctx, customer, tech)
    version = PolicyVersion.objects.get(pk=Claim.objects.get().policy_version_id)
    version.rule_set = _file_rule_set().model_dump(mode="json")
    version.save()
    return tech, str(_start(tech, claim).json()["result"]["id"])


def _photo(tech: Client, key: str) -> str:
    return str(_upload(tech, _image(), "terminal.png", key).json()["result"]["id"])


def test_file_answer_stores_the_id_shows_the_name_and_audits_the_id_only(
    ctx: Ctx, customer: Customer, _storage: None
) -> None:
    tech, ins = _file_setup(ctx, customer)
    assert _state(tech, ins)["current"]["type"] == "file"
    photo = _photo(tech, "u1")
    state = _answer(tech, ins, "qf", photo, 0, "a").json()["result"]
    row = state["answered"][0]
    assert row["value"] == photo and row["file"] == {
        "id": photo,
        "name": "terminal.png",
        "size": row["file"]["size"],
        "content_type": "image/png",
    }
    assert state["current"]["id"] == "q1"
    assert ClaimPhoto.objects.get(pk=photo).inspection_id == int(ins)
    entry = AuditEntry.objects.get(command="answer.submit")
    assert entry.after["file_id"] == photo and "terminal" not in f"{entry.before} {entry.after}"
    # it is served to its owner by a signed URL, and to nobody else
    url = tech.get(f"/api/claim-photos/{photo}/url").json()["result"]["url"]
    assert tech.get(url).status_code == 200
    assert _tech("t2").get(url).status_code == 403


def test_file_answer_refuses_missing_used_foreign_and_bad_ids(
    ctx: Ctx, customer: Customer, _storage: None
) -> None:
    tech, ins = _file_setup(ctx, customer)
    other = _tech("t2")
    foreign = _photo(other, "x")
    for value in ("999999", "abc", foreign, True, ["1"], ""):
        response = _answer(tech, ins, "qf", value, 0)
        assert response.status_code == 422, value
        assert (
            response.json()["error"]["details"][0]["message"]
            == "The file is no longer available. Upload it again."
        )
    photo = _photo(tech, "u1")
    assert _answer(tech, ins, "qf", photo, 0, "a").status_code == 200
    # an image already used by an answer cannot answer again
    Answer.objects.all().delete()
    Inspection.objects.update(answer_seq=0)
    assert _answer(tech, ins, "qf", photo, 0, "b").status_code == 422
    assert Answer.objects.count() == 0


def test_non_images_never_become_files(ctx: Ctx, customer: Customer, _storage: None) -> None:
    tech, _ = _file_setup(ctx, customer)
    response = _upload(tech, b"not an image", "x.png", "bad")
    assert response.status_code == 422 and ClaimPhoto.objects.count() == 0


def test_replacing_a_file_supersedes_and_leaves_the_old_one_to_the_cleanup(
    ctx: Ctx, customer: Customer, _storage: None
) -> None:
    tech, ins = _file_setup(ctx, customer)
    first = _photo(tech, "u1")
    _answer(tech, ins, "qf", first, 0, "a")
    row = _state(tech, ins)["answered"][0]["answer_id"]
    assert (
        _edit(tech, ins, row, first, 1, "same").json()["result"]["answer_seq"] == 1
    )  # same file: nothing
    second = _photo(tech, "u2")
    state = _edit(tech, ins, row, second, 1, "b").json()["result"]
    assert state["answer_seq"] == 2 and state["answered"][0]["file"]["id"] == second
    assert ClaimPhoto.objects.get(pk=first).detached_at is not None
    assert ClaimPhoto.objects.get(pk=second).detached_at is None
    old = timezone.now() - datetime.timedelta(hours=25)
    ClaimPhoto.objects.filter(pk=first).update(detached_at=old)
    call_command("cleanup_claim_photos")
    assert set(ClaimPhoto.objects.values_list("pk", flat=True)) == {int(second)}


def test_cleanup_keeps_a_file_that_answers_a_question(
    ctx: Ctx, customer: Customer, _storage: None
) -> None:
    tech, ins = _file_setup(ctx, customer)
    photo = _photo(tech, "u1")
    _answer(tech, ins, "qf", photo, 0, "a")
    ClaimPhoto.objects.update(created_at=timezone.now() - datetime.timedelta(hours=48))
    call_command("cleanup_claim_photos")
    assert ClaimPhoto.objects.filter(pk=photo).exists()


def test_deleting_the_claim_stops_serving_answer_files(
    ctx: Ctx, customer: Customer, _storage: None
) -> None:
    tech, ins = _file_setup(ctx, customer)
    photo = _photo(tech, "u1")
    _answer(tech, ins, "qf", photo, 0, "a")
    claim = Claim.objects.get()
    assert (
        tech.delete(f"/api/claims/{claim.pk}", headers={"Idempotency-Key": "d"}).status_code == 200
    )
    assert ClaimPhoto.objects.get(pk=photo).detached_at is not None
    assert tech.get(f"/api/claim-photos/{photo}/url").status_code == 404
