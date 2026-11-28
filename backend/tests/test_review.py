from typing import Any

import pytest
from django.test import Client

from catalog.models import Category
from commands.models import AuditEntry
from policies.models import Policy, PolicyUpload, PolicyVersion, ReviewMark, VersionStatus
from tests.test_clauses import _storage, admin, technician  # noqa: F401  (fixtures)
from tests.test_rules_authoring import BOOL, NUMBER, Ctx, _q, _send, group, rng

pytestmark = pytest.mark.django_db
# ruff: noqa: F811


@pytest.fixture
def ctx(admin: Client) -> Ctx:
    return Ctx(admin)


def _result(ctx: Ctx) -> dict[str, Any]:
    result: dict[str, Any] = ctx.client.get(f"{ctx.base}/rule-set").json()["result"]
    return result


def _seed(ctx: Ctx) -> tuple[str, str]:
    """One rule and one question; returns their ids."""
    v, s = ctx.fact_id(NUMBER), ctx.fact_id(BOOL)
    rule = ctx.rule(group(rng(v, "0", "7", True, True))).json()["result"]["rules"][0]
    assert _q(ctx, s, "Is the seal intact?").status_code == 200
    return str(rule["id"]), str(_result(ctx)["questions"][0]["id"])


def _mark(ctx: Ctx, item: str, expected: str | None = None, key: str | None = None) -> Any:
    items = _result(ctx)["rules"] + _result(ctx)["questions"]
    current = next(i["content_hash"] for i in items if i["id"] == item)
    return ctx.client.put(
        f"{ctx.base}/review/{item}",
        {"expected_hash": expected or current},
        content_type="application/json",
        HTTP_IDEMPOTENCY_KEY=key or ctx.key(),
    )


def _clear(ctx: Ctx, item: str, key: str | None = None) -> Any:
    return ctx.client.delete(
        f"{ctx.base}/review/{item}",
        content_type="application/json",
        HTTP_IDEMPOTENCY_KEY=key or ctx.key(),
    )


def test_fresh_items_are_unreviewed_and_the_summary_counts_them(ctx: Ctx) -> None:
    empty = _result(ctx)
    assert empty["review"] == {"reviewed": 0, "total": 0}
    rule, question = _seed(ctx)
    got = _result(ctx)
    assert got["review"] == {"reviewed": 0, "total": 2}
    assert (got["rules"][0]["reviewed"], got["rules"][0]["edited"]) == (False, False)
    assert (got["questions"][0]["reviewed"], got["questions"][0]["edited"]) == (False, False)
    assert len({rule, question}) == 2


def test_marking_stores_the_hash_audits_and_counts(ctx: Ctx) -> None:
    rule, question = _seed(ctx)
    audits = AuditEntry.objects.count()
    response = _mark(ctx, rule)
    assert response.status_code == 200, response.content
    got = response.json()["result"]
    assert got["rules"][0]["reviewed"] is True and got["review"] == {"reviewed": 1, "total": 2}
    assert got["questions"][0]["reviewed"] is False
    assert AuditEntry.objects.count() == audits + 1
    entry = AuditEntry.objects.latest("id")
    assert entry.command == "review.mark" and entry.target_id == rule
    assert entry.before is None and entry.after == {
        "reviewed_hash": got["rules"][0]["content_hash"]
    }
    assert _mark(ctx, question).status_code == 200
    assert _result(ctx)["review"] == {"reviewed": 2, "total": 2}


def test_editing_a_reviewed_item_unchecks_it_and_flags_edited_until_re_marked(ctx: Ctx) -> None:
    rule, _question = _seed(ctx)
    assert _mark(ctx, rule).status_code == 200
    current = _result(ctx)["rules"][0]
    body = {
        "condition": group(
            rng(current["condition"]["operands"][0]["fact_id"], "0", "8", True, True)
        ),
        "outcome": "reject",
        "clause_id": ctx.clauses[0]["id"],
    }
    assert _send(ctx.client, "put", f"{ctx.base}/rules/{rule}", body, ctx.key()).status_code == 200
    after = _result(ctx)["rules"][0]
    assert (after["reviewed"], after["edited"]) == (False, True)
    assert _result(ctx)["review"] == {"reviewed": 0, "total": 2}
    assert _mark(ctx, rule).status_code == 200
    again = _result(ctx)["rules"][0]
    assert (again["reviewed"], again["edited"]) == (True, False)


def test_unticking_clears_the_mark_and_audits_once(ctx: Ctx) -> None:
    rule, _ = _seed(ctx)
    assert _mark(ctx, rule).status_code == 200
    audits = AuditEntry.objects.count()
    cleared = _clear(ctx, rule)
    assert cleared.status_code == 200
    assert cleared.json()["result"]["rules"][0]["reviewed"] is False
    assert AuditEntry.objects.count() == audits + 1
    entry = AuditEntry.objects.latest("id")
    assert entry.command == "review.clear" and entry.after is None and entry.before is not None
    assert _clear(ctx, rule).status_code == 200
    assert AuditEntry.objects.count() == audits + 1  # nothing to clear: no second audit row


def test_a_stale_hash_fails_and_writes_nothing(ctx: Ctx) -> None:
    rule, _ = _seed(ctx)
    audits = AuditEntry.objects.count()
    response = _mark(ctx, rule, expected="0" * 64)
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "StaleBase"
    assert AuditEntry.objects.count() == audits and ReviewMark.objects.count() == 0


def test_an_unknown_or_foreign_item_is_a_validation_error(ctx: Ctx) -> None:
    rule, _ = _seed(ctx)
    mine = PolicyVersion.objects.get(upload=ctx.upload)
    other_upload = PolicyUpload.objects.create(
        brand=ctx.upload.brand, uploaded_by=ctx.upload.uploaded_by
    )
    other_policy = Policy.objects.create(
        brand=ctx.upload.brand, category=Category.objects.create(name="Chargers")
    )
    PolicyVersion.objects.create(policy=other_policy, upload=other_upload, rule_set=mine.rule_set)
    current = {i["id"]: i["content_hash"] for i in _result(ctx)["rules"]}
    deleted = _send(
        ctx.client, "delete", f"{ctx.base}/rules/{rule}", None, ctx.key(), current[rule]
    )
    assert deleted.status_code == 200  # the rule now exists only in the other version
    for item in (rule, "r-unknown"):
        put = ctx.client.put(
            f"{ctx.base}/review/{item}",
            {"expected_hash": current[rule]},
            content_type="application/json",
            HTTP_IDEMPOTENCY_KEY=ctx.key(),
        )
        assert put.status_code == 422
        assert put.json()["error"]["code"] == "Validation"
        assert _clear(ctx, item).status_code == 422
    assert ReviewMark.objects.count() == 0


def test_replaying_a_mark_with_the_same_key_writes_one_audit_row(ctx: Ctx) -> None:
    rule, _ = _seed(ctx)
    first = _mark(ctx, rule, key="same")
    audits = AuditEntry.objects.count()
    second = _mark(ctx, rule, key="same")
    assert first.status_code == second.status_code == 200
    assert AuditEntry.objects.count() == audits and ReviewMark.objects.count() == 1


def test_a_version_in_review_is_editable_but_approved_and_archived_are_not(ctx: Ctx) -> None:
    rule, _ = _seed(ctx)
    version = PolicyVersion.objects.get(upload=ctx.upload)
    version.status = VersionStatus.IN_REVIEW
    version.save()
    assert _result(ctx)["editable"] is True
    assert _mark(ctx, rule).status_code == 200
    for status in (VersionStatus.APPROVED, VersionStatus.ARCHIVED):
        version.status = status
        version.save()
        assert _result(ctx)["editable"] is False
        assert _clear(ctx, rule).status_code == 422
        assert _mark(ctx, rule).status_code == 422
    assert ReviewMark.objects.count() == 1


def test_deleting_an_item_removes_its_mark(ctx: Ctx) -> None:
    rule, question = _seed(ctx)
    assert _mark(ctx, rule).status_code == 200 and _mark(ctx, question).status_code == 200
    current = {
        i["id"]: i["content_hash"] for i in _result(ctx)["rules"] + _result(ctx)["questions"]
    }
    assert (
        _send(ctx.client, "delete", f"{ctx.base}/rules/{rule}", None, ctx.key(), current[rule])
    ).status_code == 200
    assert (
        _send(
            ctx.client,
            "delete",
            f"{ctx.base}/questions/{question}",
            None,
            ctx.key(),
            current[question],
        )
    ).status_code == 200
    assert ReviewMark.objects.count() == 0


def test_review_endpoints_refuse_technician_and_anonymous(ctx: Ctx, technician: Client) -> None:
    rule, _ = _seed(ctx)
    for client, status in ((technician, 403), (Client(), 401)):
        put = client.put(
            f"{ctx.base}/review/{rule}",
            {"expected_hash": "x"},
            content_type="application/json",
            HTTP_IDEMPOTENCY_KEY="z",
        )
        delete = client.delete(
            f"{ctx.base}/review/{rule}", content_type="application/json", HTTP_IDEMPOTENCY_KEY="z"
        )
        assert put.status_code == delete.status_code == status
    assert ReviewMark.objects.count() == 0


def test_clear_replay_writes_one_audit_row_and_status_is_untouched(ctx: Ctx) -> None:
    rule, _ = _seed(ctx)
    assert _mark(ctx, rule).status_code == 200
    before = AuditEntry.objects.filter(command="review.clear").count()
    one = _clear(ctx, rule, key="same-clear")
    two = _clear(ctx, rule, key="same-clear")
    assert one.json() == two.json()
    assert AuditEntry.objects.filter(command="review.clear").count() == before + 1
    assert PolicyVersion.objects.get().status == VersionStatus.DRAFT


def test_refused_commands_report_validation_and_write_nothing(ctx: Ctx) -> None:
    rule, _ = _seed(ctx)
    version = PolicyVersion.objects.get()
    version.status = VersionStatus.ARCHIVED
    version.save()
    audits = AuditEntry.objects.count()
    response = _mark(ctx, rule)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "Validation"
    assert _clear(ctx, rule).status_code == 422
    assert AuditEntry.objects.count() == audits and ReviewMark.objects.count() == 0


def test_questions_are_listed_by_order_and_an_edit_audits_once_with_a_new_hash(ctx: Ctx) -> None:
    rule, first = _seed(ctx)
    assert (
        _q(
            ctx, next(f["id"] for f in _result(ctx)["facts"] if not f["asked"]), "Second?"
        ).status_code
        == 200
    )
    got = _result(ctx)
    assert [q["order"] for q in got["questions"]] == sorted(q["order"] for q in got["questions"])
    assert _mark(ctx, rule).status_code == 200
    old = next(r for r in _result(ctx)["rules"] if r["id"] == rule)
    audits = AuditEntry.objects.count()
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
    assert AuditEntry.objects.count() == audits + 1
    new = next(r for r in _result(ctx)["rules"] if r["id"] == rule)
    assert new["content_hash"] != old["content_hash"] and new["edited"] is True
    assert first
