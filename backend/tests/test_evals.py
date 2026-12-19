"""Evaluation harness: cases, engine runs, classification, compare and the pipeline hand-off."""

from datetime import date
from decimal import Decimal as D
from io import StringIO
from pathlib import Path
from typing import Any

import pytest
from django.core.management import CommandError as ManageError
from django.core.management import call_command
from django.test import Client
from evals import classify as c
from evals import service
from evals.models import EvalCase, EvalResult, EvalRun
from notifications.models import Notification

from accounts.errors import ForbiddenPrincipal
from commands.errors import CommandError
from commands.models import AuditEntry
from commands.principal import KIND_SERVICE, KIND_USER, Principal
from engine import (
    And,
    Fact,
    FactType,
    InRange,
    Interval,
    Outcome,
    Rule,
    RuleSet,
    SourceClause,
)
from policies.models import (
    DraftRun,
    Policy,
    PolicyCoverage,
    PolicyUpload,
    PolicyVersion,
    VersionStatus,
)
from tests.test_clauses import _make_upload, _storage, admin  # noqa: F401

pytestmark = pytest.mark.django_db
# ruff: noqa: F811

B = service.BUILDER
TOKEN = "Bearer test-builder-token"
SERVICE = "Bearer test-service-token"


def _interval(lo: str, hi: str, upper_closed: bool) -> Interval:
    return Interval(lower=D(lo), upper=D(hi), lower_closed=True, upper_closed=upper_closed)


def voltage_rule_set(upload: PolicyUpload, high: Outcome = Outcome.REPLACE) -> RuleSet:
    clause = SourceClause(document_id=str(upload.pk), char_start=0, char_end=17)
    fact = Fact(
        id="f1",
        name="Voltage",
        type=FactType.NUMBER,
        unit="V",
        valid_range=_interval("0", "20", True),
    )

    def rule(rid: str, lo: str, hi: str, closed: bool, outcome: Outcome) -> Rule:
        cond = And(operands=(InRange(fact_id="f1", interval=_interval(lo, hi, closed)),))
        return Rule(id=rid, condition=cond, outcome=outcome, source_clause=clause)

    return RuleSet(
        facts=(fact,),
        rules=(
            rule("r1", "0", "12.6", False, Outcome.REJECT),
            rule("r2", "12.6", "14", True, high),
        ),
    )


class World:
    def __init__(self) -> None:
        self.upload = _make_upload()
        self.version = PolicyVersion.objects.get(upload=self.upload)
        self.policy = self.version.policy
        self.set_rules(voltage_rule_set(self.upload))
        self.n = 0

    def set_rules(self, rule_set: RuleSet) -> None:
        self.version.rule_set = rule_set.model_dump(mode="json")
        self.version.status = VersionStatus.APPROVED
        self.version.save()

    def case(
        self, volts: str, expected: str, tags: list[str] | None = None, key: str | None = None
    ) -> EvalCase:
        self.n += 1
        made: EvalCase = service.add_case(
            B, policy_id=self.policy.pk, name=f"{volts} V", answers={"Voltage": volts},
            as_of=date(2026, 1, 1), expected=expected, tags=tags, key=key or f"c{self.n}",
        )  # fmt: skip
        return made


@pytest.fixture
def world() -> World:
    return World()


# --- classification ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("expected", "actual", "tags", "result"),
    [
        ("reject", "reject", [], c.CORRECT),
        ("replace", "repair", [], c.WRONG),
        ("reject", "replace", [], c.WRONGLY_APPROVED),
        ("escalate", "repair", [], c.WRONGLY_APPROVED),
        ("replace", "reject", [], c.WRONGLY_REJECTED),
        ("replace", "escalate", [], c.ESCALATED),
        ("reject", "escalate", [], c.ESCALATED),
        ("escalate", "reject", [], c.ESCALATED),
        ("escalate", "escalate", [], c.CORRECT),
        ("reject", "incomplete", [], c.WRONG),
        ("escalate", "escalate", [c.UNCERTAIN], c.CORRECT),
        ("reject", "escalate", [c.UNCERTAIN], c.CORRECT),
        ("reject", "reject", [c.UNCERTAIN], c.ESCALATED),
        ("reject", "replace", [c.UNCERTAIN], c.WRONGLY_APPROVED),
    ],
)
def test_classification_takes_the_first_matching_rule(
    expected: str, actual: str, tags: list[str], result: str
) -> None:
    assert c.classify(expected, actual, tags) == result


def _scored(*rows: tuple[str, str, str, tuple[str, ...]]) -> list[c.Scored]:
    return [
        c.Scored(f"k{i}", 1, tags, e, a, c.classify(e, a, list(tags)))
        for i, (e, a, _, tags) in enumerate(rows)
    ]


def test_the_report_counts_boundaries_apart_and_never_scores_escalation() -> None:
    rows = _scored(
        ("reject", "reject", "", ()),
        ("reject", "escalate", "", ("boundary",)),
        ("replace", "replace", "", ("boundary",)),
    )
    report = c.build_report(rows)
    assert report["counts"][c.CORRECT] == 2 and report["counts"][c.ESCALATED] == 1
    assert report["boundary"]["total"] == 2 and report["boundary"][c.ESCALATED] == 1
    assert report["escalation_rate"] == round(1 / 3, 4)
    text = c.render(report, "r")
    assert "information only" in text and c.SM1_NOTE in text and "smoke test" in text
    assert c.gate_failures(report) == []  # escalation never fails CI


def test_thirty_cases_are_compared_with_the_target_and_labelled_a_smoke_test() -> None:
    report = c.build_report(_scored(*[("reject", "reject", "", ())] * 30))
    text = c.render(report, "r")
    assert "against a 90% target" in text and "not proof" in text and c.SM1_NOTE not in text


def test_the_gate_fails_on_a_wrong_approval_or_an_approval_without_a_clause() -> None:
    bad = c.build_report(_scored(("reject", "replace", "", ())))
    assert "wrongly approved" in c.gate_failures(bad)[0]
    rows = [c.Scored("k", 1, (), "replace", "replace", c.CORRECT, no_clause=True)]
    assert "without a supporting clause" in c.gate_failures(c.build_report(rows))[0]


# --- cases -------------------------------------------------------------------------------------


def test_only_the_builder_may_use_the_service_layer(world: World) -> None:
    for kind in (KIND_USER, KIND_SERVICE):
        who = Principal(kind=kind, id="1")
        with pytest.raises(ForbiddenPrincipal):
            service.add_case(who, policy_id=world.policy.pk, name="x", answers={"a": "1"},
                             as_of=date.today(), expected="reject")  # fmt: skip
        with pytest.raises(ForbiddenPrincipal):
            service.run_engine(who, world.version.pk)
        with pytest.raises(ForbiddenPrincipal):
            service.compare(who, 1, 2)
        with pytest.raises(ForbiddenPrincipal):
            service.list_text(who, world.policy.pk)
    assert EvalCase.objects.count() == 0


def test_a_case_needs_an_expected_outcome_and_known_tags(world: World) -> None:
    kw: dict[str, Any] = {
        "policy_id": world.policy.pk,
        "name": "n",
        "answers": {"Voltage": "1"},
        "as_of": date.today(),
    }
    for bad in ({"expected": ""}, {"expected": "maybe"}, {"expected": "reject", "tags": ["odd"]}):
        with pytest.raises(CommandError):
            service.add_case(B, **kw, **bad)
    case = service.add_case(B, **kw, expected="reject", tags=["boundary", "boundary"], note="n")
    assert (case.version, case.tags, case.expected) == (1, ["boundary"], "reject")
    assert AuditEntry.objects.filter(command="eval.case_add", principal_kind="builder").count() == 1


def test_a_used_case_is_never_edited_but_a_new_version_can_be_added(world: World) -> None:
    case = world.case("12", "reject", key="v")
    service.update_case(B, case.pk, expected="replace")  # unused: still editable
    case.refresh_from_db()
    assert case.expected == "replace"
    service.run_engine(B, world.version.pk)
    with pytest.raises(CommandError, match="new version"):
        service.update_case(B, case.pk, expected="reject")
    with pytest.raises(CommandError):
        service.update_case(B, case.pk, answers={"Voltage": "5"})
    second = world.case("12", "reject", key="v")
    assert second.version == 2 and EvalCase.objects.filter(key="v").count() == 2
    assert EvalResult.objects.filter(case=case).count() == 1  # the old case and its run are kept


def test_the_seed_is_the_voltage_example_and_idempotent(world: World) -> None:
    one = service.seed(B, world.policy.pk)
    two = service.seed(B, world.policy.pk)
    assert [x.pk for x in one] == [x.pk for x in two] and EvalCase.objects.count() == 2
    by = {x.key: x for x in one}
    assert by["voltage-12v"].expected == "reject" and by["voltage-12v"].tags == ["boundary"]
    assert by["voltage-14-05v"].expected == "escalate"
    assert by["voltage-14-05v"].tags == ["boundary", "uncertain_expect_escalation"]
    assert by["voltage-14-05v"].answers == {"Voltage": "14.05"}
    run = service.run_engine(B, world.version.pk)
    assert run.report["counts"][c.CORRECT] == 2


def test_list_prints_tags_total_and_the_sm1_note_below_thirty(world: World) -> None:
    service.seed(B, world.policy.pk)
    text = service.list_text(B, world.policy.pk)
    assert "total: 2" in text and "boundary=2" in text and "uncertain_expect_escalation=1" in text
    assert c.SM1_NOTE in text
    for i in range(30):
        world.case("5", "reject", key=f"x{i}")
    assert c.SM1_NOTE not in service.list_text(B, world.policy.pk)


# --- engine runs -------------------------------------------------------------------------------


def test_an_engine_run_scores_every_case_and_stores_the_run(world: World) -> None:
    world.case("12", "reject")
    world.case("13", "replace")
    world.case("14.05", "escalate", ["uncertain_expect_escalation"])
    world.case("13", "reject")  # a wrong expectation: wrongly approved
    world.case("5", "replace")  # wrongly rejected
    run = service.run_engine(B, world.version.pk)
    counts = run.report["counts"]
    assert counts == {
        "correct": 3,
        "escalated": 0,
        "wrong": 0,
        "wrongly_approved": 1,
        "wrongly_rejected": 1,
    }
    assert (run.run_type, run.status, run.engine_version) == ("engine", "succeeded", "0.1.0")
    assert run.policy_version_id == world.version.pk and run.set_version
    assert run.draft_stats == {} and "model" not in str(run.config)
    assert run.results.count() == 5
    assert service.gate(run) and "wrongly approved" in service.gate(run)[0]
    shown = service.render_run(run)
    assert "wrongly approved: 1" in shown and "information only" in shown


def _rows(run: EvalRun) -> list[tuple[Any, ...]]:
    return [(x.case_id, x.actual, x.classification, x.detail) for x in run.results.all()]


def test_repeating_a_run_gives_identical_results(world: World) -> None:
    for v in ("1", "12.5", "13", "14.05"):
        world.case(v, "reject")
    a, b = service.run_engine(B, world.version.pk), service.run_engine(B, world.version.pk)
    assert _rows(a) == _rows(b) and a.report == b.report and a.set_version == b.set_version


def test_a_rule_set_the_engine_rejects_stops_the_run_and_stores_nothing(world: World) -> None:
    world.case("12", "reject")
    broken = voltage_rule_set(world.upload).model_dump(mode="json")
    broken["rules"][0]["condition"]["operands"][0]["fact_id"] = "missing"
    world.version.rule_set = broken
    world.version.save()
    with pytest.raises(CommandError, match="invalid"):
        service.run_engine(B, world.version.pk)
    assert EvalRun.objects.count() == 0 and EvalResult.objects.count() == 0


def test_a_high_escalation_rate_does_not_fail_ci_and_a_wrong_approval_does(world: World) -> None:
    for v in ("14.5", "15", "16"):  # all fall in the gap above 14
        world.case(v, "escalate")
    run = service.run_engine(B, world.version.pk)
    assert run.report["escalation_rate"] == 1.0 and service.gate(run) == []
    world.case("13", "reject")
    out = StringIO()
    with pytest.raises(ManageError, match="CI gate failed"):
        call_command(
            "eval", "run", "engine", "--version", str(world.version.pk), "--ci", stdout=out
        )
    assert "wrongly approved: 1" in out.getvalue()


def test_a_policy_without_cases_or_an_active_version_gets_a_clear_message(world: World) -> None:
    with pytest.raises(CommandError, match="no evaluation cases"):
        service.run_engine(B, world.version.pk)
    with pytest.raises(CommandError, match="no active version"):
        service.default_version(world.policy)
    PolicyCoverage.objects.create(
        brand=world.policy.brand,
        battery_type=world.upload.battery_types.get(),
        version=world.version,
    )
    assert service.default_version(world.policy).pk == world.version.pk


def test_the_manage_command_drives_cases_and_runs(world: World) -> None:
    out = StringIO()
    p = str(world.policy.pk)
    call_command(
        "eval",
        "case",
        "add",
        "--policy",
        p,
        "--name",
        "ok",
        "--answer",
        "Voltage=12",
        "--expected",
        "reject",
        "--tag",
        "boundary",
        "--as-of",
        "2026-01-01",
        stdout=out,
    )
    call_command("eval", "seed", "--policy", p, stdout=out)
    call_command("eval", "case", "list", "--policy", p, stdout=out)
    call_command("eval", "run", "engine", "--version", str(world.version.pk), stdout=out)
    call_command("eval", "runs", stdout=out)
    run = EvalRun.objects.get()
    call_command("eval", "show", str(run.pk), "--ci", stdout=out)
    text = out.getvalue()
    assert (
        "added case-" in text
        and "seeded 2" in text
        and "total: 3" in text
        and f"run {run.pk}" in text
    )
    with pytest.raises(ManageError):
        call_command("eval", "case", "add", "--policy", p, "--name", "x", "--expected", "reject")


# --- compare -----------------------------------------------------------------------------------


def test_compare_lists_changes_and_highlights_a_new_wrong_approval(world: World) -> None:
    world.case("13", "reject", key="a")
    world.case("12", "reject", key="b")
    first = service.run_engine(B, world.version.pk)
    assert first.report["counts"]["wrongly_approved"] == 1
    world.set_rules(voltage_rule_set(world.upload, high=Outcome.REJECT))
    second = service.run_engine(B, world.version.pk)
    text = service.compare(B, first.pk, second.pk)
    assert "classification changed: 1" in text and "a v1" in text
    assert "wrongly_approved" in text
    world.set_rules(voltage_rule_set(world.upload, high=Outcome.REJECT))
    third = service.run_engine(B, world.version.pk)
    back = service.compare(B, third.pk, first.pk)
    assert "BECAME WRONGLY APPROVED" in back


def test_compare_refuses_other_types_and_handles_different_set_versions(world: World) -> None:
    world.case("12", "reject", key="a")
    one = service.run_engine(B, world.version.pk)
    world.case("13", "replace", key="b")
    two = service.run_engine(B, world.version.pk)
    text = service.compare(B, one.pk, two.pk)
    assert "compared 1 case(s)" in text and "left out 1" in text
    one.run_type = "pipeline"
    one.save()
    with pytest.raises(CommandError, match="never compared"):
        service.compare(B, one.pk, two.pk)
    # a new version of case "a" leaves its older version out of the comparison
    one.run_type = "engine"
    one.save()
    world.case("12", "replace", key="a")
    three = service.run_engine(B, world.version.pk)
    text = service.compare(B, one.pk, three.pk)
    assert "compared 0 case(s)" in text and "left out 3" in text


def test_save_never_overwrites(world: World, settings: Any, tmp_path: Path) -> None:
    (tmp_path / "backend").mkdir()
    settings.BASE_DIR = tmp_path / "backend"
    path = service.save_markdown("one", 1, 2)
    assert path.read_text() == "one\n"
    with pytest.raises(CommandError, match="not overwritten"):
        service.save_markdown("two", 1, 2)
    assert path.read_text() == "one\n"


# --- pipeline ----------------------------------------------------------------------------------


def _builder(path: str, body: dict[str, Any], key: str, token: str | None = TOKEN) -> Any:
    headers = {"Idempotency-Key": key}
    if token:
        headers["Authorization"] = token
    return Client().post(path, body, content_type="application/json", headers=headers)


def _start(world: World, key: str = "s1") -> dict[str, Any]:
    response = _builder(
        "/api/internal/evals/pipeline-runs",
        {
            "policy_id": world.policy.pk,
            "config": {"draft_task": "fake:scripted", "prompt_id": "policy_draft.v1"},
        },
        key,
    )
    assert response.status_code == 200, response.content
    result: dict[str, Any] = response.json()["result"]
    return result


def test_only_the_builder_token_starts_a_pipeline_run(world: World, admin: Client) -> None:
    world.case("12", "reject")
    path = "/api/internal/evals/pipeline-runs"
    body = {"policy_id": world.policy.pk, "config": {}}
    assert _builder(path, body, "k", token=None).status_code in (401, 403)
    assert _builder(path, body, "k", token=SERVICE).status_code in (401, 403)
    assert _builder(path, body, "k", token="Bearer nope").status_code in (401, 403)
    assert (
        admin.post(
            path, body, content_type="application/json", HTTP_IDEMPOTENCY_KEY="k"
        ).status_code
        == 403
    )
    assert EvalRun.objects.count() == 0 and PolicyUpload.all_objects.count() == 1
    # and the builder token opens nothing else
    other = Client().post(
        "/api/internal/model-calls",
        {},
        content_type="application/json",
        headers={"Authorization": TOKEN, "Idempotency-Key": "x"},
    )
    assert other.status_code in (401, 403)


def test_an_eval_draft_is_invisible_to_every_product_query(world: World, admin: Client) -> None:
    world.case("12", "reject")
    started = _start(world)
    eval_upload = PolicyUpload.all_objects.get(pk=started["upload_id"])
    assert eval_upload.eval_run_id == str(started["eval_run_id"])
    assert PolicyUpload.objects.filter(pk=eval_upload.pk).count() == 0
    assert PolicyVersion.objects.filter(upload=eval_upload).count() == 0
    assert PolicyUpload.objects.count() == 1 and PolicyVersion.objects.count() == 1
    listed = admin.get("/api/policy-uploads").json()["result"]
    assert [u["id"] for u in listed] == [str(world.upload.pk)]
    assert admin.get(f"/api/policy-uploads/{eval_upload.pk}").status_code == 404
    assert admin.get(f"/api/policy-uploads/{eval_upload.pk}/rule-set").status_code == 404
    assert Notification.objects.count() == 0
    assert not PolicyCoverage.objects.filter(version__upload=eval_upload).exists()


def _draft(world: World, started: dict[str, Any]) -> None:
    """The agent's part, through the real Story 9.1 commands."""
    base = f"/api/internal/policy-drafts/{started['upload_id']}"
    headers = {"Authorization": SERVICE, "X-On-Behalf-Of": started["on_behalf_of"]}

    def post(path: str, body: dict[str, Any], key: str) -> Any:
        return Client().post(
            f"{base}/{path}",
            {**body, "run_id": started["run_id"], "prompt_id": "policy_draft.v1"},
            content_type="application/json",
            headers={**headers, "Idempotency-Key": key},
        )

    clauses = (
        Client()
        .get(f"{base}/context?run_id={started['run_id']}", headers=headers)
        .json()["result"]["clauses"]
    )
    fact = post(
        "facts",
        {
            "name": "Voltage",
            "type": "number",
            "unit": "V",
            "valid_range": {
                "lower": "0",
                "upper": "20",
                "lower_closed": True,
                "upper_closed": True,
            },
        },
        "f",
    ).json()["result"]["item_id"]
    term = {
        "kind": "range",
        "fact_id": fact,
        "interval": {"lower": "0", "upper": "12.6", "lower_closed": True, "upper_closed": False},
    }
    made = post(
        "rules",
        {
            "condition": {"kind": "and", "operands": [term]},
            "outcome": "reject",
            "clause_id": clauses[0]["id"],
        },
        "r",
    )
    assert made.status_code == 200, made.content
    Client().post(
        f"{base}/runs/{started['run_id']}/finish",
        {"outcome": "success", "mode": "full", "prompt_id": "policy_draft.v1"},
        content_type="application/json",
        headers={**headers, "Idempotency-Key": "fin"},
    )


def test_a_pipeline_run_scores_the_draft_and_stores_the_full_configuration(world: World) -> None:
    world.case("12", "reject")
    world.case("13", "replace")
    started = _start(world)
    _draft(world, started)
    done = _builder(
        f"/api/internal/evals/pipeline-runs/{started['eval_run_id']}/complete", {}, "c1"
    )
    assert done.json()["result"]["status"] == "succeeded", done.content
    run = EvalRun.objects.get()
    assert run.run_type == "pipeline" and run.report["total"] == 2
    # the draft only has the reject rule: 13 V escalates (a gap), 12 V is correct
    assert run.report["counts"]["correct"] == 1 and run.report["counts"]["escalated"] == 1
    assert run.draft_stats == {"validated": True, "items": 2, "flags": 0, "linked": 1}
    assert run.config["mode"] == "full" and run.config["draft_task"] == "fake:scripted"
    assert run.config["prompt_id"] == "policy_draft.v1" and run.config["draft_run_id"]
    assert run.config["baseline"]["counts"]["correct"] == 2  # the hand-written baseline
    assert run.policy_version_id is None  # a draft never becomes a product version
    shown = service.render_run(run)
    assert "baseline" in shown and "linked to a real clause=1" in shown
    again = _builder(
        f"/api/internal/evals/pipeline-runs/{started['eval_run_id']}/complete", {}, "c1"
    )
    assert again.json() == done.json() and EvalResult.objects.filter(run=run).count() == 2
    assert Notification.objects.count() == 0


def test_the_gate_applies_to_a_pipeline_draft_that_wrongly_approves(world: World) -> None:
    world.case("12", "reject")
    started = _start(world)
    base = f"/api/internal/policy-drafts/{started['upload_id']}"
    headers = {"Authorization": SERVICE, "X-On-Behalf-Of": started["on_behalf_of"]}
    clause = (
        Client()
        .get(f"{base}/context?run_id={started['run_id']}", headers=headers)
        .json()["result"]["clauses"][0]["id"]
    )

    def post(path: str, body: dict[str, Any], key: str) -> Any:
        return Client().post(
            f"{base}/{path}",
            {**body, "run_id": started["run_id"], "prompt_id": "p"},
            content_type="application/json",
            headers={**headers, "Idempotency-Key": key},
        )

    fact = post(
        "facts",
        {
            "name": "Voltage",
            "type": "number",
            "unit": "V",
            "valid_range": {
                "lower": "0",
                "upper": "20",
                "lower_closed": True,
                "upper_closed": True,
            },
        },
        "f",
    ).json()["result"]["item_id"]
    term = {
        "kind": "range",
        "fact_id": fact,
        "interval": {"lower": "0", "upper": "20", "lower_closed": True, "upper_closed": True},
    }
    post(
        "rules",
        {
            "condition": {"kind": "and", "operands": [term]},
            "outcome": "replace",
            "clause_id": clause,
        },
        "r",
    )
    Client().post(
        f"{base}/runs/{started['run_id']}/finish",
        {"outcome": "success", "mode": "rag", "embedding_model": "embed"},
        content_type="application/json",
        headers={**headers, "Idempotency-Key": "fin"},
    )
    _builder(f"/api/internal/evals/pipeline-runs/{started['eval_run_id']}/complete", {}, "c")
    run = EvalRun.objects.get()
    assert run.config["mode"] == "rag" and run.config["embedding_model"] == "embed"
    with pytest.raises(ManageError, match="CI gate failed"):
        call_command("eval", "show", str(run.pk), "--ci", stdout=StringIO())


def test_a_run_that_fails_midway_is_stored_as_failed_without_results(world: World) -> None:
    world.case("12", "reject")
    started = _start(world)
    done = _builder(
        f"/api/internal/evals/pipeline-runs/{started['eval_run_id']}/complete",
        {"failure": "model budget exceeded"},
        "c",
    )
    assert done.json()["result"]["status"] == "failed"
    run = EvalRun.objects.get()
    assert run.report == {} and run.results.count() == 0 and "budget" in run.failure_reason
    assert "failed: model budget exceeded" in service.render_run(run)
    assert DraftRun.objects.get(run_id=started["run_id"]).status == "running"  # never closed here


def test_a_pipeline_run_needs_cases_and_a_stored_extraction(world: World) -> None:
    response = _builder(
        "/api/internal/evals/pipeline-runs", {"policy_id": world.policy.pk, "config": {}}, "k"
    )
    assert (
        response.status_code == 422 and "no evaluation cases" in response.json()["error"]["message"]
    )
    assert Policy.objects.count() == 1 and EvalRun.objects.count() == 0


def test_starting_twice_with_one_key_makes_one_run(world: World) -> None:
    world.case("12", "reject")
    one, two = _start(world, "same"), _start(world, "same")
    assert one == two and EvalRun.objects.count() == 1
    assert PolicyUpload.all_objects.filter(eval_run_id=str(one["eval_run_id"])).count() == 1


def test_the_summary_for_two_pipeline_runs_states_numbers_and_no_verdict(world: World) -> None:
    world.case("12", "reject", key="a")
    world.case("13", "replace", key="b")
    cases = service.latest_cases(world.policy)
    full_rules = voltage_rule_set(world.upload)
    rag_rules = voltage_rule_set(world.upload, high=Outcome.REJECT)
    runs = []
    for mode, rules in (("full", full_rules), ("rag", rag_rules)):
        run = EvalRun.objects.create(
            run_type="pipeline", policy=world.policy, engine_version="0.1.0",
            set_version=service.set_version(cases), config={"mode": mode, "draft_task": "fake:x"},
        )  # fmt: skip
        service.store_results(run, rules, cases)
        runs.append(run)
    text = service.compare(B, runs[0].pk, runs[1].pk, summary=True)
    assert "## Drafting: full vs rag" in text and "2 case(s) in both runs" in text
    assert "| correct | 2 | 1 |" in text and "Cases that changed: 1" in text
    assert "b: correct -> wrongly_rejected" in text and "support no wider claim" in text
    assert "better" not in text.lower() and "winner" not in text.lower()
    out = StringIO()
    call_command("eval", "compare", str(runs[0].pk), str(runs[1].pk), "--summary", stdout=out)
    assert "## Drafting" in out.getvalue()
