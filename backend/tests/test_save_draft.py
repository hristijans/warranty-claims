from typing import Any

import pytest
from django.test import Client

from commands.models import AuditEntry
from policies.models import PolicyVersion, VersionStatus
from tests.test_clauses import _storage, admin, technician  # noqa: F401  (fixtures)
from tests.test_rules_authoring import Ctx

pytestmark = pytest.mark.django_db
# ruff: noqa: F811


@pytest.fixture
def ctx(admin: Client) -> Ctx:
    return Ctx(admin)


def _save(client: Client, ctx: Ctx, expected: str = "draft", key: str | None = None) -> Any:
    return client.post(
        f"{ctx.base}/save-draft",
        {"expected_status": expected},
        content_type="application/json",
        HTTP_IDEMPOTENCY_KEY=key or ctx.key(),
    )


def _status(ctx: Ctx) -> str:
    return str(PolicyVersion.objects.get(upload=ctx.upload).status)


def test_save_draft_moves_to_in_review_with_one_audit_row(ctx: Ctx) -> None:
    audits = AuditEntry.objects.count()
    response = _save(ctx.client, ctx)
    assert response.status_code == 200, response.content
    assert response.json()["result"]["version_status"] == "in_review"
    assert _status(ctx) == "in_review"
    assert AuditEntry.objects.count() == audits + 1
    entry = AuditEntry.objects.latest("id")
    assert entry.command == "policy.save_draft"
    assert entry.before == {"status": "draft"}
    assert entry.after == {"status": "in_review"}


def test_saving_again_keeps_in_review_and_audits(ctx: Ctx) -> None:
    assert _save(ctx.client, ctx).status_code == 200
    again = _save(ctx.client, ctx, "in_review")
    assert again.status_code == 200 and _status(ctx) == "in_review"
    last = AuditEntry.objects.filter(command="policy.save_draft").latest("id")
    assert last.before == {"status": "in_review"} and last.after == {"status": "in_review"}
    assert AuditEntry.objects.filter(command="policy.save_draft").count() == 2


def test_a_stale_expected_status_is_refused(ctx: Ctx) -> None:
    assert _save(ctx.client, ctx).status_code == 200
    audits = AuditEntry.objects.count()
    stale = _save(ctx.client, ctx, "draft")
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "StaleBase"
    assert AuditEntry.objects.count() == audits and _status(ctx) == "in_review"


@pytest.mark.parametrize("status", [VersionStatus.APPROVED, VersionStatus.ARCHIVED])
def test_other_statuses_are_validation_naming_the_status(ctx: Ctx, status: str) -> None:
    version = PolicyVersion.objects.get(upload=ctx.upload)
    version.status = status
    version.save()
    audits = AuditEntry.objects.count()
    response = _save(ctx.client, ctx, status)
    assert response.status_code == 422 and response.json()["error"]["code"] == "Validation"
    assert status in response.json()["error"]["message"]
    assert _status(ctx) == status and AuditEntry.objects.count() == audits


def test_replay_writes_one_audit_row(ctx: Ctx) -> None:
    one, two = _save(ctx.client, ctx, key="same"), _save(ctx.client, ctx, key="same")
    assert one.json() == two.json()
    assert AuditEntry.objects.filter(command="policy.save_draft").count() == 1


def test_roles_write_nothing(ctx: Ctx, technician: Client) -> None:
    for client, status in ((technician, 403), (Client(), 401)):
        assert _save(client, ctx, key="z").status_code == status
    assert _status(ctx) == "draft"
    assert AuditEntry.objects.filter(command="policy.save_draft").count() == 0


def test_the_upload_list_and_source_carry_the_version_status(ctx: Ctx) -> None:
    listed = ctx.client.get("/api/policy-uploads").json()["result"]
    assert [u["version_status"] for u in listed] == ["draft"]
    assert _save(ctx.client, ctx).status_code == 200
    again = ctx.client.get("/api/policy-uploads").json()["result"]
    assert [(u["version_status"], u["openable"]) for u in again] == [("in_review", True)]
    source = ctx.client.get(f"{ctx.base}/source").json()["result"]
    assert source["upload"]["version_status"] == "in_review" and source["editable"] is True


@pytest.mark.parametrize("status", [VersionStatus.APPROVED, VersionStatus.ARCHIVED])
def test_approved_and_archived_open_read_only_and_refuse_whatever_was_expected(
    ctx: Ctx, status: str
) -> None:
    version = PolicyVersion.objects.get(upload=ctx.upload)
    version.status = status
    version.save()
    row = ctx.client.get("/api/policy-uploads").json()["result"][0]
    assert (
        row["version_status"] == status and row["openable"] is True
    )  # opens the read-only view (3.7)
    assert _save(ctx.client, ctx, "draft").status_code == 422


def test_other_edits_leave_a_draft_a_draft(ctx: Ctx) -> None:
    from tests.test_rules_authoring import BOOL, NUMBER, group, rng

    v = ctx.fact_id(NUMBER)
    assert ctx.rule(group(rng(v, "0", "7", True, True))).status_code == 200
    ctx.fact_id(BOOL)
    assert _status(ctx) == "draft"
    assert AuditEntry.objects.filter(command="policy.save_draft").count() == 0


def test_an_unknown_or_unready_upload_is_refused_without_audit(ctx: Ctx) -> None:
    missing = ctx.client.post(
        "/api/policy-uploads/99999/save-draft",
        {"expected_status": "draft"},
        content_type="application/json",
        HTTP_IDEMPOTENCY_KEY="m",
    )
    assert missing.status_code in (404, 422)
    ctx.upload.status = "ingesting"
    ctx.upload.save()
    assert _save(ctx.client, ctx).status_code == 422
    assert AuditEntry.objects.filter(command="policy.save_draft").count() == 0
