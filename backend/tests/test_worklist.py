from typing import Any

import pytest
from django.test import Client

from commands.models import AuditEntry
from policies import ruleset as logic
from policies.flags import flag_state
from policies.models import FindingAck, PolicyVersion, VersionStatus, WorklistItem
from tests.test_clauses import _storage, admin, technician  # noqa: F401  (fixtures)
from tests.test_rules_authoring import BOOL, NUMBER, Ctx, _q, group, rng

pytestmark = pytest.mark.django_db
# ruff: noqa: F811


@pytest.fixture
def ctx(admin: Client) -> Ctx:
    return Ctx(admin)


def _rs(ctx: Ctx) -> dict[str, Any]:
    result: dict[str, Any] = ctx.client.get(f"{ctx.base}/rule-set").json()["result"]
    return result


def _findings(ctx: Ctx) -> dict[str, Any]:
    result: dict[str, Any] = ctx.client.get(f"{ctx.base}/range-findings").json()["result"]
    return result


def _seed(ctx: Ctx) -> tuple[str, str]:
    v, s = ctx.fact_id(NUMBER), ctx.fact_id(BOOL)
    rule = ctx.rule(group(rng(v, "0", "7", True, True))).json()["result"]["rules"][0]["id"]
    assert _q(ctx, s, "Is the seal intact?").status_code == 200
    return str(rule), str(_rs(ctx)["questions"][0]["id"])


def _flag(ctx: Ctx, item: str, note: str = "Unclear wording", key: str | None = None) -> Any:
    return ctx.client.post(
        f"{ctx.base}/worklist",
        {"item_id": item, "note": note},
        content_type="application/json",
        HTTP_IDEMPOTENCY_KEY=key or ctx.key(),
    )


def _act(ctx: Ctx, flag: str, action: str, key: str | None = None) -> Any:
    return ctx.client.post(
        f"{ctx.base}/worklist/{flag}/{action}",
        content_type="application/json",
        HTTP_IDEMPOTENCY_KEY=key or ctx.key(),
    )


def _gap(ctx: Ctx) -> str:
    v = next(f["id"] for f in _rs(ctx)["facts"] if f["name"] == "Voltage")
    assert ctx.rule(group(rng(v, "8", "15", True, True))).status_code == 200
    found = _findings(ctx)["findings"]
    assert len(found) == 1
    return str(found[0]["finding_id"])


def _ack(ctx: Ctx, finding: str, key: str | None = None) -> Any:
    return ctx.client.put(
        f"{ctx.base}/range-findings/{finding}/acknowledge",
        content_type="application/json",
        HTTP_IDEMPOTENCY_KEY=key or ctx.key(),
    )


def test_flag_stores_note_audits_and_shows_on_the_row(ctx: Ctx) -> None:
    rule, question = _seed(ctx)
    audits = AuditEntry.objects.count()
    response = _flag(ctx, rule, "  Is 7 V inclusive?  ")
    assert response.status_code == 200, response.content
    flags = response.json()["result"]["rules"][0]["flags"]
    assert [(f["note"], f["resolved"], f["resolved_by"]) for f in flags] == [
        ("Is 7 V inclusive?", False, None)
    ]
    assert AuditEntry.objects.count() == audits + 1
    entry = AuditEntry.objects.latest("id")
    assert entry.command == "worklist.flag" and entry.before is None
    assert entry.after == {"item_id": rule, "note": "Is 7 V inclusive?", "resolved": False}
    assert _flag(ctx, rule, "A second doubt").status_code == 200
    assert _flag(ctx, question, "Seal wording").status_code == 200
    got = _rs(ctx)
    assert len(got["rules"][0]["flags"]) == 2 and len(got["questions"][0]["flags"]) == 1


@pytest.mark.parametrize("note", ["", "   ", "x" * 301])
def test_a_blank_or_long_note_is_validation_on_note(ctx: Ctx, note: str) -> None:
    rule, _ = _seed(ctx)
    audits = AuditEntry.objects.count()
    response = _flag(ctx, rule, note)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "Validation"
    assert WorklistItem.objects.count() == 0 and AuditEntry.objects.count() == audits


def test_a_300_character_note_is_accepted_and_a_foreign_item_is_refused(ctx: Ctx) -> None:
    rule, _ = _seed(ctx)
    assert _flag(ctx, rule, "x" * 300).status_code == 200
    refused = _flag(ctx, "no-such-item")
    assert refused.status_code == 422 and refused.json()["error"]["code"] == "Validation"
    assert WorklistItem.objects.count() == 1


def test_resolve_records_who_and_when_and_reopen_audits_again(ctx: Ctx) -> None:
    rule, _ = _seed(ctx)
    flag = _flag(ctx, rule).json()["result"]["rules"][0]["flags"][0]["id"]
    done = _act(ctx, flag, "resolve")
    got = done.json()["result"]["rules"][0]["flags"][0]
    assert got["resolved"] is True and got["resolved_by"] and got["resolved_at"]
    assert AuditEntry.objects.filter(command="worklist.resolve").count() == 1
    again = _act(ctx, flag, "resolve")
    assert again.status_code == 200
    assert AuditEntry.objects.filter(command="worklist.resolve").count() == 1
    reopened = _act(ctx, flag, "reopen").json()["result"]["rules"][0]["flags"][0]
    assert reopened["resolved"] is False and reopened["resolved_by"] is None
    assert AuditEntry.objects.filter(command="worklist.reopen").count() == 1
    assert _act(ctx, flag, "reopen").status_code == 200
    assert AuditEntry.objects.filter(command="worklist.reopen").count() == 1


def test_editing_a_flagged_item_leaves_the_flag_and_deleting_it_removes_the_flag(
    ctx: Ctx,
) -> None:
    rule, _ = _seed(ctx)
    _flag(ctx, rule)
    old = _rs(ctx)["rules"][0]
    changed = ctx.client.put(
        f"{ctx.base}/rules/{rule}",
        {
            "condition": old["condition"],
            "outcome": old["outcome"],
            "priority": old["priority"] + 1,
            "clause_id": ctx.clauses[0]["id"],
            "expected_hash": old["content_hash"],
        },
        content_type="application/json",
        HTTP_IDEMPOTENCY_KEY=ctx.key(),
    )
    assert changed.status_code == 200, changed.content
    assert [f["resolved"] for f in _rs(ctx)["rules"][0]["flags"]] == [False]
    new = _rs(ctx)["rules"][0]
    deleted = ctx.client.delete(
        f"{ctx.base}/rules/{rule}?expected_hash={new['content_hash']}",
        content_type="application/json",
        HTTP_IDEMPOTENCY_KEY=ctx.key(),
    )
    assert deleted.status_code == 200, deleted.content
    assert WorklistItem.objects.count() == 0


def test_replay_creates_one_item_and_one_audit_row(ctx: Ctx) -> None:
    rule, _ = _seed(ctx)
    one, two = _flag(ctx, rule, key="same"), _flag(ctx, rule, key="same")
    assert one.json() == two.json() and WorklistItem.objects.count() == 1
    assert AuditEntry.objects.filter(command="worklist.flag").count() == 1


def test_flag_state_is_the_single_definition_of_clear(ctx: Ctx) -> None:
    rule, _ = _seed(ctx)
    version = PolicyVersion.objects.get(upload=ctx.upload)
    assert flag_state(version, logic.load(version.rule_set)).clear is True
    flag = _flag(ctx, rule).json()["result"]["rules"][0]["flags"][0]["id"]
    state = _findings(ctx)["flags"]
    assert state["clear"] is False and [a["note"] for a in state["ambiguities"]] == [
        "Unclear wording"
    ]
    _act(ctx, flag, "resolve")
    assert _findings(ctx)["flags"] == {"ambiguities": [], "findings": [], "clear": True}


def test_acknowledging_a_finding_clears_it_and_a_changed_finding_is_open_again(ctx: Ctx) -> None:
    _seed(ctx)
    finding = _gap(ctx)
    assert _findings(ctx)["flags"]["clear"] is False
    audits = AuditEntry.objects.count()
    done = _ack(ctx, finding)
    assert done.status_code == 200, done.content
    result = done.json()["result"]
    assert result["findings"][0]["acknowledged"] is True
    assert result["flags"] == {"ambiguities": [], "findings": [], "clear": True}
    assert AuditEntry.objects.count() == audits + 1
    assert _ack(ctx, finding).status_code == 200 and AuditEntry.objects.count() == audits + 1
    version = PolicyVersion.objects.get(upload=ctx.upload)
    # widen a rule: the gap changes, gets a new id and is open again; the old ack is harmless
    rid = _rs(ctx)["rules"][1]["id"]
    old = next(r for r in _rs(ctx)["rules"] if r["id"] == rid)
    v = next(f["id"] for f in _rs(ctx)["facts"] if f["name"] == "Voltage")
    changed = ctx.client.put(
        f"{ctx.base}/rules/{rid}",
        {
            "condition": group(rng(v, "9", "15", True, True)),
            "outcome": old["outcome"],
            "priority": old["priority"],
            "clause_id": ctx.clauses[0]["id"],
            "expected_hash": old["content_hash"],
        },
        content_type="application/json",
        HTTP_IDEMPOTENCY_KEY=ctx.key(),
    )
    assert changed.status_code == 200, changed.content
    after = _findings(ctx)
    assert after["findings"][0]["finding_id"] != finding
    assert after["findings"][0]["acknowledged"] is False and after["flags"]["clear"] is False
    assert FindingAck.objects.filter(version=version).count() == 1


def test_acknowledging_an_unknown_finding_is_validation(ctx: Ctx) -> None:
    _seed(ctx)
    audits = AuditEntry.objects.count()
    refused = _ack(ctx, "deadbeefdeadbeef")
    assert refused.status_code == 422 and refused.json()["error"]["code"] == "Validation"
    assert FindingAck.objects.count() == 0 and AuditEntry.objects.count() == audits


@pytest.mark.parametrize("status", [VersionStatus.APPROVED, VersionStatus.ARCHIVED])
def test_not_editable_versions_refuse_every_command(ctx: Ctx, status: str) -> None:
    rule, _ = _seed(ctx)
    flag = _flag(ctx, rule).json()["result"]["rules"][0]["flags"][0]["id"]
    finding = _gap(ctx)
    version = PolicyVersion.objects.get(upload=ctx.upload)
    version.status = status
    version.save()
    audits = AuditEntry.objects.count()
    refused = [
        _flag(ctx, rule, "again"),
        _act(ctx, flag, "resolve"),
        _act(ctx, flag, "reopen"),
        _ack(ctx, finding),
    ]
    assert [r.status_code for r in refused] == [422] * 4
    assert all(r.json()["error"]["code"] == "Validation" for r in refused)
    assert AuditEntry.objects.count() == audits and FindingAck.objects.count() == 0


def test_in_review_accepts_commands(ctx: Ctx) -> None:
    rule, _ = _seed(ctx)
    version = PolicyVersion.objects.get(upload=ctx.upload)
    version.status = VersionStatus.IN_REVIEW
    version.save()
    assert _flag(ctx, rule).status_code == 200


def test_roles_and_the_engine_input(ctx: Ctx, technician: Client) -> None:
    rule, _ = _seed(ctx)
    flag = _flag(ctx, rule).json()["result"]["rules"][0]["flags"][0]["id"]
    for client, status in ((technician, 403), (Client(), 401)):
        assert _flag_as(client, ctx, rule).status_code == status
        assert (
            client.post(
                f"{ctx.base}/worklist/{flag}/resolve",
                content_type="application/json",
                HTTP_IDEMPOTENCY_KEY="z",
            ).status_code
            == status
        )
        assert (
            client.put(
                f"{ctx.base}/range-findings/abc/acknowledge",
                content_type="application/json",
                HTTP_IDEMPOTENCY_KEY="z",
            ).status_code
            == status
        )
    assert WorklistItem.objects.get().resolved is False
    version = PolicyVersion.objects.get(upload=ctx.upload)
    assert "worklist" not in version.rule_set and "flags" not in version.rule_set
    engine_input = logic.load(version.rule_set)
    assert not hasattr(engine_input, "worklist")
    logic.check(engine_input)


def _flag_as(client: Client, ctx: Ctx, item: str) -> Any:
    return client.post(
        f"{ctx.base}/worklist",
        {"item_id": item, "note": "n"},
        content_type="application/json",
        HTTP_IDEMPOTENCY_KEY="z",
    )


def test_a_double_submit_and_bad_ids_create_nothing(ctx: Ctx) -> None:
    rule, question = _seed(ctx)
    fact = _rs(ctx)["facts"][0]["id"]
    assert _flag(ctx, rule, "Same").status_code == 200
    assert _flag(ctx, rule, "Same").status_code == 200  # new key, same open flag
    assert WorklistItem.objects.count() == 1
    assert AuditEntry.objects.filter(command="worklist.flag").count() == 1
    audits = AuditEntry.objects.count()
    assert _flag(ctx, fact).status_code == 422
    assert _flag(ctx, rule, "bad\x00note").status_code == 422
    for flag in ("abc", "²", "9" * 40, "99999"):
        for action in ("resolve", "reopen"):
            response = _act(ctx, flag, action)
            assert response.status_code == 422, (flag, action)
    assert WorklistItem.objects.count() == 1 and AuditEntry.objects.count() == audits


def test_question_flags_survive_edit_and_go_with_delete(ctx: Ctx) -> None:
    rule, question = _seed(ctx)
    assert _flag(ctx, question, "Seal wording").status_code == 200
    assert _flag(ctx, rule, "Rule doubt").status_code == 200
    q = _rs(ctx)["questions"][0]
    deleted = ctx.client.delete(
        f"{ctx.base}/questions/{question}?expected_hash={q['content_hash']}",
        content_type="application/json",
        HTTP_IDEMPOTENCY_KEY=ctx.key(),
    )
    assert deleted.status_code == 200, deleted.content
    assert list(WorklistItem.objects.values_list("item_id", flat=True)) == [rule]


def test_replay_of_resolve_and_acknowledge_writes_once(ctx: Ctx) -> None:
    rule, _ = _seed(ctx)
    flag = _flag(ctx, rule).json()["result"]["rules"][0]["flags"][0]["id"]
    one, two = _act(ctx, flag, "resolve", "r1"), _act(ctx, flag, "resolve", "r1")
    assert one.json() == two.json()
    assert AuditEntry.objects.filter(command="worklist.resolve").count() == 1
    finding = _gap(ctx)
    a, b = _ack(ctx, finding, "a1"), _ack(ctx, finding, "a1")
    assert a.json() == b.json()
    assert AuditEntry.objects.filter(command="finding.acknowledge").count() == 1


def test_acks_of_findings_that_are_gone_are_dropped(ctx: Ctx) -> None:
    _seed(ctx)
    finding = _gap(ctx)
    assert _ack(ctx, finding).status_code == 200
    FindingAck.objects.create(
        version=PolicyVersion.objects.get(upload=ctx.upload), finding_id="old"
    )
    # acknowledging again after the gap is closed is refused; the stale row is left until then
    second = _rs(ctx)["rules"][1]
    gone = ctx.client.delete(
        f"{ctx.base}/rules/{second['id']}?expected_hash={second['content_hash']}",
        content_type="application/json",
        HTTP_IDEMPOTENCY_KEY=ctx.key(),
    )
    assert gone.status_code == 200, gone.content
    assert _findings(ctx)["findings"] == [] and _findings(ctx)["flags"]["clear"] is True
    assert _ack(ctx, finding).status_code == 422
