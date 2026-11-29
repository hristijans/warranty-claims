import threading
from typing import Any

import pytest
from django.core.files.base import ContentFile
from django.db import connections
from django.test import Client

from catalog.models import BatteryType
from commands.models import AuditEntry
from policies.models import (
    AttemptStatus,
    PolicyCoverage,
    PolicyUpload,
    PolicyVersion,
    ReviewMark,
    UploadAttempt,
    VersionStatus,
)
from tests.test_approval_check import _ready
from tests.test_clauses import OFFSETS, TEXT, _storage, admin, technician  # noqa: F401
from tests.test_rules_authoring import Ctx

pytestmark = pytest.mark.django_db
# ruff: noqa: F811


@pytest.fixture
def ctx(admin: Client) -> Ctx:
    return Ctx(admin)


def _approve(client: Client, base: str, body: dict[str, str] | None = None, key: str = "a1") -> Any:
    if body is None:
        got = client.get(f"{base}/approval-check").json()["result"]
        version = PolicyVersion.objects.get(upload_id=int(base.rsplit("/", 1)[1]))
        body = {
            "expected_status": version.status,
            "rule_set_hash": got["rule_set_hash"],
            "coverage_token": got["coverage_token"],
        }
    return client.post(
        f"{base}/approve", body, content_type="application/json", HTTP_IDEMPOTENCY_KEY=key
    )


def _clone(ctx: Ctx, types: list[BatteryType] | None = None) -> str:
    """A second, fully reviewed version for the same brand; returns its base path."""
    old = PolicyUpload.objects.get(pk=ctx.upload.pk)
    upload = PolicyUpload.objects.create(
        brand=old.brand, uploaded_by=old.uploaded_by, status=old.status
    )
    upload.battery_types.set(types or list(old.battery_types.all()))
    attempt = UploadAttempt(
        upload=upload,
        number=1,
        file_name="p.pdf",
        size=1,
        content_hash="h",
        status=AttemptStatus.SUCCEEDED,
        page_offsets=OFFSETS,
    )
    attempt.file.save("p.pdf", ContentFile(b"%PDF-1"))
    attempt.text_file.save("t.txt", ContentFile(TEXT.encode()))
    attempt.save()
    source = PolicyVersion.objects.get(upload=old)
    new = PolicyVersion.objects.create(
        policy=source.policy, upload=upload, rule_set=source.rule_set
    )
    new.battery_types.set(types or list(source.battery_types.all()))
    for mark in ReviewMark.objects.filter(version=source):
        ReviewMark.objects.create(
            version=new, item_id=mark.item_id, kind=mark.kind,
            reviewed_hash=mark.reviewed_hash, marked_by=mark.marked_by,
        )  # fmt: skip
    return f"/api/policy-uploads/{upload.pk}"


def _version(ctx: Ctx) -> PolicyVersion:
    version: PolicyVersion = PolicyVersion.objects.get(upload=ctx.upload)
    return version


def test_approve_activates_the_version_for_its_pairs(ctx: Ctx) -> None:
    _ready(ctx)
    audits = AuditEntry.objects.count()
    response = _approve(ctx.client, ctx.base)
    assert response.status_code == 200, response.content
    result = response.json()["result"]
    assert result["version_status"] == "approved" and result["editable"] is False
    version = _version(ctx)
    assert version.status == VersionStatus.APPROVED
    assert version.approved_by and version.approved_at is not None
    coverage = PolicyCoverage.objects.get()
    assert coverage.version_id == version.pk
    assert AuditEntry.objects.count() == audits + 1
    entry = AuditEntry.objects.latest("id")
    assert entry.command == "policy.approve"
    assert entry.after["archived_version_ids"] == [] and len(entry.after["pairs"]) == 1


def test_open_gates_block_approval_and_change_nothing(ctx: Ctx) -> None:
    _ready(ctx)
    ctx.client.delete(
        f"{ctx.base}/review/{ctx.client.get(f'{ctx.base}/rule-set').json()['result']['rules'][0]['id']}",
        content_type="application/json",
        HTTP_IDEMPOTENCY_KEY="c1",
    )
    audits = AuditEntry.objects.count()
    response = _approve(ctx.client, ctx.base)
    assert response.status_code == 422 and response.json()["error"]["code"] == "Validation"
    assert "not reviewed" in response.json()["error"]["message"]
    assert _version(ctx).status == VersionStatus.DRAFT
    assert PolicyCoverage.objects.count() == 0 and AuditEntry.objects.count() == audits


def test_no_pairs_is_refused(ctx: Ctx) -> None:
    _ready(ctx)
    _version(ctx).battery_types.clear()
    response = _approve(ctx.client, ctx.base)
    assert response.status_code == 422 and PolicyCoverage.objects.count() == 0


@pytest.mark.parametrize("field", ["expected_status", "rule_set_hash"])
def test_a_stale_view_is_refused(ctx: Ctx, field: str) -> None:
    _ready(ctx)
    got = ctx.client.get(f"{ctx.base}/approval-check").json()["result"]
    body = {
        "expected_status": "draft",
        "rule_set_hash": got["rule_set_hash"],
        "coverage_token": got["coverage_token"],
    }
    body[field] = "in_review" if field == "expected_status" else "0" * 64
    response = _approve(ctx.client, ctx.base, body)
    assert response.status_code == 409 and response.json()["error"]["code"] == "StaleBase"
    assert _version(ctx).status == VersionStatus.DRAFT and PolicyCoverage.objects.count() == 0


def test_a_pair_claimed_since_the_view_is_refused(ctx: Ctx) -> None:
    _ready(ctx)
    other = _clone(ctx)
    opened = ctx.client.get(f"{ctx.base}/approval-check").json()["result"]
    assert _approve(ctx.client, other, key="b1").status_code == 200
    body = {
        "expected_status": "draft",
        "rule_set_hash": opened["rule_set_hash"],
        "coverage_token": opened["coverage_token"],
    }
    late = _approve(ctx.client, ctx.base, body)
    assert late.status_code == 409 and late.json()["error"]["code"] == "PairAlreadyCovered"
    assert _version(ctx).status == VersionStatus.DRAFT
    assert PolicyCoverage.objects.get().version.upload_id != ctx.upload.pk


def test_approving_a_newer_version_archives_the_old_one(ctx: Ctx) -> None:
    _ready(ctx)
    assert _approve(ctx.client, ctx.base).status_code == 200
    old = _version(ctx)
    other = _clone(ctx)
    check = ctx.client.get(f"{other}/approval-check").json()["result"]
    assert check["ready"] is True and check["question_diffs"] == []
    assert _approve(ctx.client, other, key="b1").status_code == 200
    old.refresh_from_db()
    assert old.status == VersionStatus.ARCHIVED
    assert PolicyCoverage.objects.get().version.upload_id != ctx.upload.pk
    entry = AuditEntry.objects.filter(command="policy.approve").latest("id")
    assert entry.after["archived_version_ids"] == [old.pk]


def test_a_version_still_covering_other_pairs_stays_active(ctx: Ctx) -> None:
    first = BatteryType.objects.get()
    second = BatteryType.objects.create(name="N50", brand=first.brand, category=first.category)
    ctx.upload.battery_types.add(second)
    _version(ctx).battery_types.add(second)
    _ready(ctx)
    assert _approve(ctx.client, ctx.base).status_code == 200
    other = _clone(ctx, [first])
    assert _approve(ctx.client, other, key="b1").status_code == 200
    assert _version(ctx).status == VersionStatus.APPROVED
    assert {
        c.battery_type_id: c.version.upload_id == ctx.upload.pk
        for c in PolicyCoverage.objects.all()
    } == {
        first.pk: False,
        second.pk: True,
    }


def test_questions_that_differ_from_the_active_version_are_reported(ctx: Ctx) -> None:
    _ready(ctx)
    assert _approve(ctx.client, ctx.base).status_code == 200
    other = _clone(ctx)
    version = PolicyVersion.objects.get(upload_id=int(other.rsplit("/", 1)[1]))
    version.rule_set["questions"][0]["text"] = "A different wording?"
    version.save()
    check = ctx.client.get(f"{other}/approval-check").json()["result"]
    assert [(d["brand"], d["battery_type"]) for d in check["question_diffs"]] == [("Yuasa", "N40")]


def test_an_approved_version_cannot_be_changed_by_any_command(ctx: Ctx) -> None:
    rule, seal = _ready(ctx)
    assert _approve(ctx.client, ctx.base).status_code == 200
    rs = ctx.client.get(f"{ctx.base}/rule-set").json()["result"]
    clause = ctx.clauses[0]["id"]
    n = iter(range(100))

    def send(method: str, path: str, body: dict[str, Any] | None = None) -> Any:
        return getattr(ctx.client, method)(
            f"{ctx.base}/{path}",
            body,
            content_type="application/json",
            HTTP_IDEMPOTENCY_KEY=f"k{next(n)}",
        )

    attempts = [
        send("post", "facts", {"name": "X", "type": "boolean"}),
        send(
            "post",
            "rules",
            {
                "condition": {"kind": "and", "operands": []},
                "outcome": "reject",
                "clause_id": clause,
            },
        ),
        send(
            "post",
            "questions",
            {"text": "Q?", "fact_id": seal, "trigger": None, "clause_id": clause},
        ),
        send("delete", f"rules/{rule}?expected_hash={rs['rules'][0]['content_hash']}"),
        send("put", f"review/{rule}", {"expected_hash": rs["rules"][0]["content_hash"]}),
        send("delete", f"review/{rule}"),
        send("post", f"clauses/{clause}/guidance"),
        send("post", "worklist", {"item_id": rule, "note": "n"}),
        send("post", f"clauses/{clause}/split", {"offset": 3}),
        send("post", f"clauses/{clause}/merge-next"),
        send("post", "save-draft", {"expected_status": "approved"}),
    ]
    assert [a.status_code for a in attempts] == [422] * len(attempts), [a.content for a in attempts]
    assert _version(ctx).status == VersionStatus.APPROVED
    assert (
        ctx.client.get(f"{ctx.base}/rule-set").json()["result"]["review"]["reviewed"]
        == rs["review"]["total"]
    )
    again = _approve(ctx.client, ctx.base, key="again")
    assert again.status_code == 422 and again.json()["error"]["code"] == "Validation"


def test_a_replay_with_the_same_key_approves_once(ctx: Ctx) -> None:
    _ready(ctx)
    got = ctx.client.get(f"{ctx.base}/approval-check").json()["result"]
    body = {
        "expected_status": "draft",
        "rule_set_hash": got["rule_set_hash"],
        "coverage_token": got["coverage_token"],
    }
    first = _approve(ctx.client, ctx.base, body, key="same")
    second = _approve(ctx.client, ctx.base, body, key="same")
    assert first.status_code == second.status_code == 200
    assert first.json() == second.json()
    assert AuditEntry.objects.filter(command="policy.approve").count() == 1
    assert PolicyCoverage.objects.count() == 1


def test_roles(ctx: Ctx, technician: Client) -> None:
    _ready(ctx)
    body = {"expected_status": "draft", "rule_set_hash": "x", "coverage_token": "y"}
    assert _approve(technician, ctx.base, body).status_code == 403
    assert _approve(Client(), ctx.base, body).status_code in (401, 403)
    assert PolicyCoverage.objects.count() == 0


@pytest.mark.django_db(transaction=True)
def test_two_approvals_racing_on_one_pair_yield_one_winner(ctx: Ctx, admin: Client) -> None:
    _ready(ctx)
    other = _clone(ctx)
    tokens = {
        base: admin.get(f"{base}/approval-check").json()["result"] for base in (ctx.base, other)
    }
    barrier = threading.Barrier(2)
    responses: list[Any] = []

    def worker(base: str, user_id: Any) -> None:
        try:
            client = Client()
            client.force_login(user_id)
            body = {
                "expected_status": "draft",
                "rule_set_hash": tokens[base]["rule_set_hash"],
                "coverage_token": tokens[base]["coverage_token"],
            }
            barrier.wait()
            responses.append(_approve(client, base, body, key=f"race-{base}"))
        finally:
            connections.close_all()

    user = PolicyUpload.objects.get(pk=ctx.upload.pk).uploaded_by
    threads = [threading.Thread(target=worker, args=(b, user)) for b in (ctx.base, other)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    codes = sorted(r.status_code for r in responses)
    assert codes == [200, 409], [r.content for r in responses]
    assert PolicyCoverage.objects.count() == 1
    assert PolicyVersion.objects.filter(status=VersionStatus.APPROVED).count() == 1
    assert AuditEntry.objects.filter(command="policy.approve").count() == 1
