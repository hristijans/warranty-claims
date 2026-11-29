from typing import Any

import pytest
from django.test import Client

from commands.models import AuditEntry
from policies.models import PolicyUpload, PolicyVersion, VersionStatus
from tests.test_clauses import _post, _storage, admin, technician  # noqa: F401  (fixtures)
from tests.test_review import _mark
from tests.test_rules_authoring import BOOL, NUMBER, Ctx, _cmp_bool, _q, _send, group, rng
from tests.test_worklist import _ack, _act, _flag, _gap

pytestmark = pytest.mark.django_db
# ruff: noqa: F811


@pytest.fixture
def ctx(admin: Client) -> Ctx:
    return Ctx(admin)


def _check(ctx: Ctx) -> dict[str, Any]:
    response = ctx.client.get(f"{ctx.base}/approval-check")
    assert response.status_code == 200, response.content
    result: dict[str, Any] = response.json()["result"]
    return result


def _gates(ctx: Ctx) -> dict[str, Any]:
    return {g["code"]: g for g in _check(ctx)["gates"]}


def _rs(ctx: Ctx) -> dict[str, Any]:
    result: dict[str, Any] = ctx.client.get(f"{ctx.base}/rule-set").json()["result"]
    return result


def _ready(ctx: Ctx) -> tuple[str, str]:
    """A rule that covers the whole range and the question that asks the seal; all reviewed."""
    v, s = ctx.fact_id(NUMBER), ctx.fact_id(BOOL)
    rule = ctx.rule(group(rng(v, "0", "15", True, True))).json()["result"]["rules"][0]["id"]
    assert _q(ctx, v, "What is the voltage?").status_code == 200
    assert _q(ctx, s, "Is the seal intact?").status_code == 200
    ids = [rule] + [q["id"] for q in _rs(ctx)["questions"]]
    for item in ids:
        assert _mark(ctx, item).status_code == 200
    return str(rule), s


def test_an_empty_version_reports_no_rules(ctx: Ctx) -> None:
    check = _check(ctx)
    assert check["ready"] is False
    assert set(_gates(ctx)) == {"no_rules"}
    assert _gates(ctx)["no_rules"]["target"] == "version"


def test_a_fully_reviewed_version_has_no_gates(ctx: Ctx) -> None:
    _ready(ctx)
    check = _check(ctx)
    assert check["gates"] == [] and check["ready"] is True


def test_unreviewed_items_are_listed_in_order_with_ids(ctx: Ctx) -> None:
    rule, _s = _ready(ctx)
    questions = [q["id"] for q in _rs(ctx)["questions"]]
    assert _gates(ctx) == {}
    for item in (rule, questions[1]):
        assert (
            ctx.client.delete(
                f"{ctx.base}/review/{item}",
                content_type="application/json",
                HTTP_IDEMPOTENCY_KEY=ctx.key(),
            ).status_code
            == 200
        )
    gate = _gates(ctx)["not_reviewed"]
    assert set(_gates(ctx)) == {"not_reviewed"}
    assert gate["ids"] == [rule, questions[1]] and gate["count"] == 2
    assert gate["target"] == "rule"


def test_an_edited_reviewed_item_is_unreviewed_until_re_marked(ctx: Ctx) -> None:
    rule, _s = _ready(ctx)
    v = next(f["id"] for f in _rs(ctx)["facts"] if f["name"] == "Voltage")
    edit = _send(
        ctx.client,
        "put",
        f"{ctx.base}/rules/{rule}",
        {
            "condition": group(rng(v, "0", "14", True, True)),
            "outcome": "reject",
            "clause_id": ctx.clauses[0]["id"],
        },
        ctx.key(),
    )
    assert edit.status_code == 200, edit.content
    assert _gates(ctx)["not_reviewed"]["ids"] == [rule]
    assert _mark(ctx, rule).status_code == 200
    # The edit leaves a gap at the top of the range, which is its own gate, not a review one.
    assert "not_reviewed" not in _gates(ctx)


def test_unresolved_ambiguities_and_resolving(ctx: Ctx) -> None:
    rule, _s = _ready(ctx)
    flag = _flag(ctx, rule).json()["result"]
    flag_id = next(f["id"] for f in flag["rules"][0]["flags"])
    gates = _gates(ctx)
    assert set(gates) == {"unresolved_ambiguities"}
    assert gates["unresolved_ambiguities"]["ids"] == [rule]
    assert gates["unresolved_ambiguities"]["target"] == "rule"
    assert _act(ctx, flag_id, "resolve").status_code == 200
    assert _gates(ctx) == {}


def test_range_findings_block_until_acknowledged(ctx: Ctx) -> None:
    _ready(ctx)
    v = next(f["id"] for f in _rs(ctx)["facts"] if f["name"] == "Voltage")
    rule = ctx.rule(group(rng(v, "0", "7", True, True))).json()["result"]["rules"]
    assert rule
    # Two overlapping rules now overlap on [0, 7]; the gate names the finding ids.
    gate = _gates(ctx)["unacknowledged_findings"]
    assert gate["target"] == "finding" and gate["count"] == len(gate["ids"]) >= 1
    for finding in gate["ids"]:
        assert _ack(ctx, finding).status_code == 200
    assert "unacknowledged_findings" not in _gates(ctx)


def test_a_gap_is_a_finding_gate(ctx: Ctx) -> None:
    v = ctx.fact_id(NUMBER)
    assert ctx.rule(group(rng(v, "0", "7", True, True))).status_code == 200
    assert _q(ctx, v).status_code == 200
    finding = _gap(ctx)
    assert _gates(ctx)["unacknowledged_findings"]["ids"] == [finding]


def test_a_fact_read_but_never_asked_is_unreachable(ctx: Ctx) -> None:
    v, s = ctx.fact_id(NUMBER), ctx.fact_id(BOOL)
    assert (
        ctx.rule(group(rng(v, "0", "15", True, True), _cmp_bool(s)["operands"][0])).status_code
        == 200
    )
    assert _q(ctx, v).status_code == 200
    gate = _gates(ctx)["unreachable_facts"]
    assert gate["ids"] == [s] and gate["target"] == "fact" and gate["count"] == 1
    assert _q(ctx, s, "Is the seal intact?").status_code == 200
    assert "unreachable_facts" not in _gates(ctx)


def test_unreferenced_facts_and_guidance_never_gate(ctx: Ctx) -> None:
    _ready(ctx)
    extra = ctx.fact({"name": "Colour", "type": "choice", "options": ["Red", "Blue"]})
    assert extra.status_code == 200
    kept = _post(ctx.client, f"{ctx.base}/clauses/{ctx.clauses[1]['id']}/guidance", key=ctx.key())
    assert kept.status_code == 200, kept.content
    assert _gates(ctx) == {}


def test_no_covered_pair_is_a_gate(ctx: Ctx) -> None:
    _ready(ctx)
    PolicyUpload.objects.get(pk=ctx.upload.pk).battery_types.clear()
    assert set(_gates(ctx)) == {"no_pairs"}


def test_each_gate_alone_reports_only_itself(ctx: Ctx) -> None:
    # A version that breaks exactly one gate shows exactly that gate.
    rule, _s = _ready(ctx)
    assert _flag(ctx, rule).status_code == 200
    assert set(_gates(ctx)) == {"unresolved_ambiguities"}


def test_a_stored_rule_set_the_engine_rejects_names_the_error(ctx: Ctx) -> None:
    v, _s = ctx.fact_id(NUMBER), ctx.fact_id(BOOL)
    assert ctx.rule(group(rng(v, "0", "15", True, True))).status_code == 200
    version = PolicyVersion.objects.get(upload=ctx.upload)
    version.rule_set["rules"][0]["condition"]["operands"][0]["fact_id"] = "missing"
    version.save()
    gate = _gates(ctx)["invalid_rule_set"]
    assert gate["detail"] == "rule_unknown_fact" and gate["target"] == "version"


def test_the_check_writes_and_audits_nothing(ctx: Ctx) -> None:
    _ready(ctx)
    audits = AuditEntry.objects.count()
    before = PolicyVersion.objects.values_list("status", "rule_set").get(upload=ctx.upload)
    _check(ctx)
    assert AuditEntry.objects.count() == audits
    assert PolicyVersion.objects.values_list("status", "rule_set").get(upload=ctx.upload) == before


def test_the_check_reads_an_approved_version_too(ctx: Ctx) -> None:
    _ready(ctx)
    PolicyVersion.objects.filter(upload=ctx.upload).update(status=VersionStatus.APPROVED)
    assert _check(ctx)["version_status"] == "approved"


def test_roles(ctx: Ctx, technician: Client) -> None:
    assert technician.get(f"{ctx.base}/approval-check").status_code == 403
    assert Client().get(f"{ctx.base}/approval-check").status_code in (401, 403)
