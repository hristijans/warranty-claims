import datetime
from typing import Any

import pytest
from django.test import Client

from claims.models import Answer, Claim, Evaluation, Inspection
from commands.models import AuditEntry, IdempotencyRecord
from engine import Declined, Fact, FactType, RuleSet, evaluate
from policies.models import Clause, PolicyVersion, VersionStatus
from tests.test_answers import _rule_set
from tests.test_approve import ctx  # noqa: F401
from tests.test_clauses import _storage, admin, technician  # noqa: F401
from tests.test_rules_authoring import Ctx
from tests.test_submit import _gap_rule_set

pytestmark = pytest.mark.django_db
# ruff: noqa: F811

TODAY = datetime.date(2026, 3, 4)


def _anchor(ctx: Ctx, rule_set: RuleSet) -> RuleSet:
    """Point every source clause at the first real clause of the upload."""
    clause = Clause.objects.filter(attempt__upload=ctx.upload).order_by("char_start").first()
    assert clause is not None
    data = rule_set.model_dump(mode="json")

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            if "document_id" in node:
                node.update(
                    document_id=str(ctx.upload.pk),
                    char_start=clause.char_start,
                    char_end=clause.char_end,
                )
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(data)
    return RuleSet.model_validate(data)


def _use(ctx: Ctx, rule_set: RuleSet, status: str = "draft") -> RuleSet:
    anchored = _anchor(ctx, rule_set)
    PolicyVersion.objects.filter(upload=ctx.upload).update(
        rule_set=anchored.model_dump(mode="json"), status=status
    )
    return anchored


def _sim(client: Client, ctx: Ctx, body: dict[str, Any]) -> Any:
    return client.post(f"{ctx.base}/simulate", body, content_type="application/json")


def _counts() -> tuple[int, ...]:
    return tuple(
        m.objects.count()
        for m in (Claim, Inspection, Answer, Evaluation, AuditEntry, IdempotencyRecord)
    )


def test_first_question_with_no_answers(ctx: Ctx) -> None:
    _use(ctx, _rule_set())
    response = _sim(ctx.client, ctx, {"answers": {}, "as_of": "2026-03-04"})
    assert response.status_code == 200, response.content
    result = response.json()["result"]
    assert result["kind"] == "next_question"
    assert (result["question_id"], result["question_text"], result["fact_id"]) == (
        "q1",
        "Is the case swollen?",
        "swollen",
    )
    assert result["as_of"] == "2026-03-04" and result["engine_version"]


def test_recommendation_carries_rule_ids_and_the_clause(ctx: Ctx) -> None:
    _use(ctx, _rule_set())
    body = {"answers": {"swollen": False, "volts": "12.5"}, "as_of": "2026-03-04"}
    result = _sim(ctx.client, ctx, body).json()["result"]
    assert result["kind"] == "recommendation" and result["outcome"] == "reject"
    assert result["deciding_rule_id"] == "r3" and result["matching_rule_ids"] == ["r3"]
    assert result["clause"]["label"] == "C1" and result["clause"]["text"]
    assert isinstance(result["clause"]["page"], int)


def test_gap_escalates(ctx: Ctx) -> None:
    _use(ctx, _gap_rule_set())
    body = {"answers": {"swollen": False, "volts": "13.0"}, "as_of": "2026-03-04"}
    result = _sim(ctx.client, ctx, body).json()["result"]
    assert (result["kind"], result["reason"]) == ("escalation", "gap")


def test_declined_never_approves(ctx: Ctx) -> None:
    _use(ctx, _rule_set())
    body = {"answers": {"swollen": False, "volts": {"declined": True}}, "as_of": "2026-03-04"}
    result = _sim(ctx.client, ctx, body).json()["result"]
    assert result["kind"] == "escalation" and result["fact_ids"] == ["volts"]


def test_repeat_is_byte_identical_and_default_date_is_shop_today(
    ctx: Ctx, monkeypatch: pytest.MonkeyPatch
) -> None:
    _use(ctx, _rule_set())
    monkeypatch.setattr("policies.simulate_api.shop_today", lambda: TODAY)
    body = {"answers": {"swollen": False, "volts": "11"}}
    first = _sim(ctx.client, ctx, body)
    second = _sim(ctx.client, ctx, body)
    assert first.content == second.content
    assert first.json()["result"]["as_of"] == "2026-03-04"
    explicit = _sim(ctx.client, ctx, {**body, "as_of": None})
    assert explicit.content == first.content


@pytest.mark.parametrize(
    ("answers", "fact"),
    [
        ({"nope": True}, "nope"),
        ({"swollen": "yes"}, "Swollen"),
        ({"volts": "20"}, "Voltage"),
        ({"volts": 12.5}, "Voltage"),
        ({"volts": "1e1"}, "Voltage"),
        ({"swollen": {"declined": False}}, "Swollen"),
        ({"file": "12"}, "Photo"),
        ({"file": {"declined": True, "x": 1}}, "Photo"),
    ],
)
def test_bad_answers_name_the_fact_and_evaluate_nothing(
    ctx: Ctx, answers: dict[str, Any], fact: str
) -> None:
    base = _rule_set()
    with_file = base.model_copy(
        update={"facts": (*base.facts, Fact(id="file", name="Photo", type=FactType.FILE))}
    )
    _use(ctx, with_file)
    before = _counts()
    response = _sim(ctx.client, ctx, {"answers": answers, "as_of": "2026-03-04"})
    assert response.status_code == 422, response.content
    error = response.json()["error"]
    assert error["code"] == "Validation"
    assert fact in error["message"] and error["details"][0]["field"].startswith("answers.")
    assert _counts() == before


def test_a_file_fact_can_be_declined(ctx: Ctx) -> None:
    base = _rule_set()
    _use(
        ctx,
        base.model_copy(
            update={"facts": (*base.facts, Fact(id="file", name="Photo", type=FactType.FILE))}
        ),
    )
    response = _sim(
        ctx.client, ctx, {"answers": {"file": {"declined": True}}, "as_of": "2026-03-04"}
    )
    assert response.status_code == 200, response.content


def test_an_invalid_rule_set_returns_violations(ctx: Ctx) -> None:
    good = _rule_set()
    broken = good.model_copy(update={"rules": (*good.rules, good.rules[0])})
    anchored = _anchor(ctx, broken)
    PolicyVersion.objects.filter(upload=ctx.upload).update(
        rule_set=anchored.model_dump(mode="json")
    )
    response = _sim(ctx.client, ctx, {"answers": {}})
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "Validation" and error["details"][0]["field"].startswith("rule.")


def test_an_unusable_stored_rule_set_returns_validation(ctx: Ctx) -> None:
    _use(ctx, _rule_set())
    PolicyVersion.objects.filter(upload=ctx.upload).update(rule_set={})
    response = _sim(ctx.client, ctx, {"answers": {}})
    assert (response.status_code, response.json()["error"]["code"]) == (422, "Validation")


def test_declined_must_be_exactly_true(ctx: Ctx) -> None:
    _use(ctx, _rule_set())
    for bad in ({"declined": 1}, {"declined": False}, {"declined": True, "x": 1}):
        response = _sim(ctx.client, ctx, {"answers": {"swollen": bad}})
        assert response.status_code == 422, bad


@pytest.mark.parametrize("status", list(VersionStatus.values))
def test_matches_a_direct_engine_call_for_every_status_and_writes_nothing(
    ctx: Ctx, status: str
) -> None:
    rule_set = _use(ctx, _rule_set(), status)
    before = _counts()
    cases: list[dict[str, Any]] = [
        {},
        {"swollen": True},
        {"swollen": False},
        {"swollen": False, "volts": "10.5"},
        {"swollen": False, "volts": "12.0"},
        {"swollen": False, "volts": "12.5"},
        {"swollen": False, "volts": {"declined": True}},
        {"swollen": {"declined": True}},
    ]
    for answers in cases:
        engine = {
            k: (Declined if isinstance(v, dict) else _typed(k, v)) for k, v in answers.items()
        }
        direct = evaluate(rule_set, engine, TODAY)
        got = _sim(ctx.client, ctx, {"answers": answers, "as_of": TODAY.isoformat()})
        assert got.status_code == 200, got.content
        result = got.json()["result"]
        assert result["kind"] == _kind(direct)
        assert result["engine_version"] == direct.engine_version
        for key in ("question_id", "deciding_rule_id", "reason"):
            if hasattr(direct, key):
                assert result[key] == str(getattr(direct, key))
        if hasattr(direct, "outcome"):
            assert result["outcome"] == str(direct.outcome)
        if hasattr(direct, "fact_ids"):
            assert result["fact_ids"] == list(direct.fact_ids)
        if hasattr(direct, "rule_ids"):
            assert result["rule_ids"] == list(direct.rule_ids)
        if hasattr(direct, "matching_rule_ids"):
            assert result["matching_rule_ids"] == list(direct.matching_rule_ids)
    assert _counts() == before


def _typed(fact_id: str, value: Any) -> Any:
    from decimal import Decimal

    return Decimal(value) if fact_id == "volts" else value


def _kind(decision: Any) -> str:
    return {
        "NextQuestion": "next_question",
        "Recommendation": "recommendation",
        "Escalation": "escalation",
    }[type(decision).__name__]


def test_no_rows_or_audit_are_written(ctx: Ctx) -> None:
    _use(ctx, _rule_set())
    before = _counts()

    def versions() -> list[Any]:
        return list(
            PolicyVersion.objects.filter(upload=ctx.upload).values_list("rule_set", "status")
        )

    snapshot = versions()
    _sim(ctx.client, ctx, {"answers": {"swollen": True}, "as_of": "2026-03-04"})
    assert _counts() == before and versions() == snapshot


def test_technician_and_anonymous_are_refused(ctx: Ctx, technician: Client) -> None:
    _use(ctx, _rule_set())
    for client, status in ((technician, 403), (Client(), 401)):
        response = _sim(client, ctx, {"answers": {}})
        assert response.status_code == status


def test_unknown_upload_is_404(ctx: Ctx) -> None:
    response = ctx.client.post(
        "/api/policy-uploads/999999/simulate", {"answers": {}}, content_type="application/json"
    )
    assert response.status_code == 404
