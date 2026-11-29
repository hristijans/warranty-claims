from typing import Any

import pytest
from django.test import Client

from commands.models import AuditEntry
from policies.models import PolicyVersion
from tests.test_approval_check import _ready
from tests.test_approve import _approve, _clone, ctx  # noqa: F401  (fixture)
from tests.test_clauses import _storage, admin, technician  # noqa: F401  (fixtures)
from tests.test_rules_authoring import Ctx

pytestmark = pytest.mark.django_db
# ruff: noqa: F811


def _view(client: Client, base: str) -> Any:
    return client.get(f"{base}/version-view")


def _hashes(view: dict[str, Any]) -> dict[str, str]:
    content = view["content"]
    return {i["id"]: i["content_hash"] for i in content["rules"] + content["questions"]}


def test_an_approved_version_shows_header_content_and_history(ctx: Ctx) -> None:
    _ready(ctx)
    assert _approve(ctx.client, ctx.base).status_code == 200
    audits = AuditEntry.objects.count()
    response = _view(ctx.client, ctx.base)
    assert response.status_code == 200, response.content
    view = response.json()["result"]
    assert view["status"] == "approved" and view["brand"] == "Yuasa"
    assert view["battery_types"] == ["N40"]
    assert view["approved_by"] == "u-admin"
    assert view["approved_at"] and view["replaced_by"] is None
    assert view["content"]["editable"] is False
    assert [q["text"] for q in view["content"]["questions"]]
    assert [h["current"] for h in view["history"]] == [True]
    assert AuditEntry.objects.count() == audits


def test_an_archived_version_names_its_replacement_and_stays_frozen(ctx: Ctx) -> None:
    _ready(ctx)
    assert _approve(ctx.client, ctx.base).status_code == 200
    before = _hashes(_view(ctx.client, ctx.base).json()["result"])
    other = _clone(ctx)
    assert _approve(ctx.client, other, key="b1").status_code == 200
    old = _view(ctx.client, ctx.base).json()["result"]
    assert old["status"] == "archived"
    assert old["replaced_by"]["upload_id"] == other.rsplit("/", 1)[1]
    assert old["replaced_by"]["approved_at"] and old["archived_at"]
    assert _hashes(old) == before
    # Newest first, each its own entry, the viewed one marked current.
    assert [h["upload_id"] for h in old["history"]] == [
        other.rsplit("/", 1)[1],
        str(ctx.upload.pk),
    ]
    assert [h["current"] for h in old["history"]] == [False, True]
    new = _view(ctx.client, other).json()["result"]
    assert new["status"] == "approved" and new["replaced_by"] is None


def test_the_stored_rule_set_of_an_archived_version_is_untouched(ctx: Ctx) -> None:
    _ready(ctx)
    assert _approve(ctx.client, ctx.base).status_code == 200
    stored = PolicyVersion.objects.get(upload=ctx.upload).rule_set
    assert _approve(ctx.client, _clone(ctx), key="b1").status_code == 200
    assert PolicyVersion.objects.get(upload=ctx.upload).rule_set == stored


def test_a_version_in_progress_reports_its_status_for_the_redirect(ctx: Ctx) -> None:
    _ready(ctx)
    assert _view(ctx.client, ctx.base).json()["result"]["status"] == "draft"


def test_roles(ctx: Ctx, technician: Client) -> None:
    _ready(ctx)
    assert _view(technician, ctx.base).status_code == 403
    assert _view(Client(), ctx.base).status_code in (401, 403)
