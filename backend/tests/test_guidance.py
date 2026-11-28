from typing import Any

import pytest
from django.test import Client

from commands.models import AuditEntry
from policies import ruleset as logic
from policies.models import GuidanceText, PolicyVersion, VersionStatus
from tests.test_clauses import (  # noqa: F401  (fixtures)
    TEXT,
    _link,
    _make_upload,
    _post,
    _source,
    _storage,
    admin,
    technician,
)

pytestmark = pytest.mark.django_db
# ruff: noqa: F811


def _clauses(client: Client, upload: Any) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = _source(client, upload).json()["result"]["clauses"]
    return result


def _keep(client: Client, upload: Any, clause: str, key: str = "k1") -> Any:
    return _post(client, f"/api/policy-uploads/{upload.pk}/clauses/{clause}/guidance", key=key)


def _remove(client: Client, upload: Any, clause: str, key: str = "k1") -> Any:
    return client.delete(
        f"/api/policy-uploads/{upload.pk}/clauses/{clause}/guidance",
        content_type="application/json",
        HTTP_IDEMPOTENCY_KEY=key,
    )


def test_keep_stores_only_the_span_audits_and_tags_the_clause(admin: Client) -> None:
    upload = _make_upload()
    clause = _clauses(admin, upload)[1]
    response = _keep(admin, upload, clause["id"])
    assert response.status_code == 200, response.content
    shown = response.json()["result"]["clauses"]
    assert [c["guidance"] for c in shown] == [False, True, False]
    assert shown[1]["link_count"] == 1 and shown[1]["linked"][0]["kind"] == "guidance"
    item = GuidanceText.objects.get()
    assert (item.char_start, item.char_end) == (clause["char_start"], clause["char_end"])
    assert item.document_id == str(upload.pk)
    entry = AuditEntry.objects.get(command="guidance.keep")
    assert entry.before is None and entry.after is not None
    assert (entry.target_type, entry.target_id) == ("guidance", str(GuidanceText.objects.get().pk))
    assert set(entry.after) == {"document_id", "char_start", "char_end"}


def test_keep_twice_is_validation_and_a_linked_clause_can_be_kept(admin: Client) -> None:
    upload = _make_upload()
    clause = _clauses(admin, upload)[1]
    _link(upload, clause["char_start"], clause["char_end"], "rules")
    assert _keep(admin, upload, clause["id"]).status_code == 200
    again = _keep(admin, upload, clause["id"], key="k2")
    assert again.status_code == 422 and again.json()["error"]["code"] == "Validation"
    assert GuidanceText.objects.count() == 1
    assert AuditEntry.objects.filter(command="guidance.keep").count() == 1


def test_remove_deletes_audits_and_a_missing_item_is_a_quiet_no_op(admin: Client) -> None:
    upload = _make_upload()
    clause = _clauses(admin, upload)[0]
    assert _remove(admin, upload, clause["id"]).status_code == 200
    assert AuditEntry.objects.count() == 0
    _keep(admin, upload, clause["id"])
    done = _remove(admin, upload, clause["id"], key="k2")
    assert done.status_code == 200 and done.json()["result"]["clauses"][0]["guidance"] is False
    assert GuidanceText.objects.count() == 0
    assert AuditEntry.objects.filter(command="guidance.remove").count() == 1


def test_replay_changes_nothing_twice(admin: Client) -> None:
    upload = _make_upload()
    clause = _clauses(admin, upload)[0]
    one, two = _keep(admin, upload, clause["id"]), _keep(admin, upload, clause["id"])
    assert one.json() == two.json() and GuidanceText.objects.count() == 1
    assert AuditEntry.objects.filter(command="guidance.keep").count() == 1


def test_remove_replay_does_not_undo_a_later_keep(admin: Client) -> None:
    upload = _make_upload()
    clause = _clauses(admin, upload)[0]
    _keep(admin, upload, clause["id"])
    first = _remove(admin, upload, clause["id"], key="r")
    assert _keep(admin, upload, clause["id"], key="k2").status_code == 200
    again = _remove(admin, upload, clause["id"], key="r")
    assert again.json() == first.json() and GuidanceText.objects.count() == 1
    entry = AuditEntry.objects.get(command="guidance.remove")
    assert entry.after is None and entry.before is not None


def test_guidance_blocks_split_and_merge_with_the_right_wording(admin: Client) -> None:
    upload = _make_upload()
    clauses = _clauses(admin, upload)
    _keep(admin, upload, clauses[1]["id"])
    base = f"/api/policy-uploads/{upload.pk}/clauses"
    cases = [
        (f"{base}/{clauses[1]['id']}/split", {"offset": clauses[1]["char_start"] + 5}),
        (f"{base}/{clauses[1]['id']}/merge-next", {}),
        (f"{base}/{clauses[0]['id']}/merge-next", {}),
    ]
    for i, (path, body) in enumerate(cases):
        response = _post(admin, path, body, key=f"b{i}")
        assert response.status_code == 409, path
        assert response.json()["error"]["details"] == {"count": 1, "things": "guidance"}


def test_in_use_wording_names_every_kind_present(admin: Client) -> None:
    upload = _make_upload()
    clause = _clauses(admin, upload)[1]
    _link(upload, clause["char_start"], clause["char_end"], "rules")
    _keep(admin, upload, clause["id"])
    response = _post(admin, f"/api/policy-uploads/{upload.pk}/clauses/{clause['id']}/merge-next")
    assert response.json()["error"]["details"] == {"count": 2, "things": "rules and guidance"}


@pytest.mark.parametrize("status", [VersionStatus.APPROVED, VersionStatus.ARCHIVED])
def test_not_editable_versions_refuse_both_commands(admin: Client, status: str) -> None:
    upload = _make_upload()
    clause = _clauses(admin, upload)[0]
    _keep(admin, upload, clause["id"], key="a")
    version = PolicyVersion.objects.get(upload=upload)
    version.status = status
    version.save()
    refused = [_keep(admin, upload, clause["id"], key="b"), _remove(admin, upload, clause["id"])]
    assert [r.status_code for r in refused] == [422, 422]
    assert all(r.json()["error"]["code"] == "Validation" for r in refused)
    assert GuidanceText.objects.count() == 1
    assert _source(admin, upload).json()["result"]["editable"] is False


def test_in_review_is_editable_and_foreign_clause_is_validation(admin: Client) -> None:
    upload = _make_upload()
    clause = _clauses(admin, upload)[0]
    version = PolicyVersion.objects.get(upload=upload)
    version.status = VersionStatus.IN_REVIEW
    version.save()
    assert _keep(admin, upload, clause["id"]).status_code == 200
    assert _source(admin, upload).json()["result"]["editable"] is True
    audits = AuditEntry.objects.count()
    for refused in (_keep(admin, upload, "99999", key="x"), _remove(admin, upload, "99999", "y")):
        assert refused.status_code == 422 and refused.json()["error"]["code"] == "Validation"
    assert GuidanceText.objects.count() == 1 and AuditEntry.objects.count() == audits


def test_roles(admin: Client, technician: Client) -> None:
    upload = _make_upload()
    clause = _clauses(admin, upload)[0]
    base = f"/api/policy-uploads/{upload.pk}"
    assert _keep(technician, upload, clause["id"]).status_code == 403
    assert _keep(Client(), upload, clause["id"]).status_code == 401
    assert _remove(technician, upload, clause["id"]).status_code == 403
    assert technician.get(f"{base}/guidance").status_code == 403
    assert Client().get(f"{base}/guidance").status_code == 401
    assert GuidanceText.objects.count() == 0 and AuditEntry.objects.count() == 0


def test_read_endpoint_lists_label_page_and_text_from_the_clause(admin: Client) -> None:
    upload = _make_upload()
    clauses = _clauses(admin, upload)
    _keep(admin, upload, clauses[2]["id"])
    _keep(admin, upload, clauses[0]["id"], key="k2")
    got = admin.get(f"/api/policy-uploads/{upload.pk}/guidance").json()["result"]["guidance"]
    assert [(g["label"], g["page"]) for g in got] == [("C1", 1), ("C3", 2)]
    assert got[1]["text"] == "Gamma clause three."
    assert got[0]["text"] == TEXT[: len("Alpha clause one.\nstill one.")]


def test_guidance_never_reaches_the_engine_and_leaves_review_counts_alone(admin: Client) -> None:
    upload = _make_upload()
    clause = _clauses(admin, upload)[0]
    base = f"/api/policy-uploads/{upload.pk}/rule-set"
    before = admin.get(base).json()["result"]
    _keep(admin, upload, clause["id"])
    after = admin.get(base).json()["result"]
    assert after == before and "guidance" not in after
    assert after["review"] == {"reviewed": 0, "total": 0}
    version = PolicyVersion.objects.get(upload=upload)
    assert "guidance" not in version.rule_set
    engine_input = logic.load(version.rule_set)
    assert not hasattr(engine_input, "guidance")
    logic.check(engine_input)
