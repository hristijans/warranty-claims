from pathlib import Path
from typing import Any

import pytest
from django.core.files.base import ContentFile
from django.test import Client

from accounts.models import ROLE_ADMIN, ROLE_TECHNICIAN, User
from catalog.models import BatteryType, Brand, Category
from commands.models import AuditEntry
from policies import clauses as logic
from policies.models import (
    AttemptStatus,
    Clause,
    Policy,
    PolicyUpload,
    PolicyVersion,
    UploadAttempt,
    UploadStatus,
)

pytestmark = pytest.mark.django_db

TEXT = "Alpha clause one.\nstill one.\n\nBeta clause two.\n\n\n  Gamma clause three.  \n"
# pages start at 0 and at the start of "Gamma"
OFFSETS = [0, TEXT.index("Gamma") - 2]


@pytest.fixture(autouse=True)
def _storage(settings: Any, tmp_path: Path) -> None:
    settings.MEDIA_ROOT = tmp_path


def _client(role: str) -> Client:
    user = User.objects.create_user(
        username=f"u-{role}", password="correct-horse-battery", role=role
    )
    client = Client()
    client.force_login(user)
    return client


@pytest.fixture
def admin() -> Client:
    return _client(ROLE_ADMIN)


@pytest.fixture
def technician() -> Client:
    return _client(ROLE_TECHNICIAN)


def _make_upload(
    text: str = TEXT, status: str = str(UploadStatus.READY_FOR_REVIEW)
) -> PolicyUpload:
    brand = Brand.objects.create(name="Yuasa")
    category = Category.objects.create(name="Batteries")
    kind = BatteryType.objects.create(name="N40", brand=brand, category=category)
    user = User.objects.create_user(username="owner", password="x", role=ROLE_ADMIN)
    upload: PolicyUpload = PolicyUpload.objects.create(brand=brand, uploaded_by=user, status=status)
    upload.battery_types.set([kind])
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
    attempt.text_file.save("t.txt", ContentFile(text.encode()))
    attempt.save()
    policy = Policy.objects.create(brand=brand, category=category)
    version = PolicyVersion.objects.create(
        policy=policy, upload=upload, rule_set={"schema_version": 1}
    )
    version.battery_types.set([kind])
    return upload


def _source(client: Client, upload: PolicyUpload) -> Any:
    return client.get(f"/api/policy-uploads/{upload.pk}/source")


def _labels(response: Any) -> list[str]:
    return [c["label"] for c in response.json()["result"]["clauses"]]


def _link(upload: PolicyUpload, start: int, end: int, kind: str = "rules") -> None:
    attempt = upload.attempts.get()
    version = PolicyVersion.objects.get(upload=upload)
    item = {
        "id": f"{kind}-1",
        "source_clause": {"document_id": attempt.upload_id, "char_start": start, "char_end": end},
    }
    version.rule_set = {**version.rule_set, kind: [item]}
    version.save()


def _post(client: Client, path: str, body: dict[str, Any] | None = None, key: str = "k1") -> Any:
    return client.post(path, body or {}, content_type="application/json", HTTP_IDEMPOTENCY_KEY=key)


def test_initial_split_is_deterministic_trimmed_and_covers_all_text() -> None:
    spans = logic.initial_spans(TEXT)
    pieces = [TEXT[s.start : s.end] for s in spans]
    assert pieces == ["Alpha clause one.\nstill one.", "Beta clause two.", "Gamma clause three."]
    assert logic.initial_spans(TEXT) == spans
    assert "".join("".join(p.split()) for p in pieces) == "".join(TEXT.split())
    assert all(a.end <= b.start for a, b in zip(spans, spans[1:], strict=False))
    assert logic.initial_spans("   \n\n  ") == []


def test_source_lists_clauses_with_labels_pages_text_and_creates_once(admin: Client) -> None:
    upload = _make_upload()
    response = _source(admin, upload)
    assert response.status_code == 200, response.content
    clauses = response.json()["result"]["clauses"]
    assert [c["label"] for c in clauses] == ["C1", "C2", "C3"]
    assert [c["page"] for c in clauses] == [1, 1, 2]
    assert clauses[0]["text"] == "Alpha clause one.\nstill one."
    assert all(c["link_count"] == 0 and c["linked"] == [] for c in clauses)
    ids = [c["id"] for c in clauses]
    again = [c["id"] for c in _source(admin, upload).json()["result"]["clauses"]]
    assert ids == again and Clause.objects.count() == 3


def test_source_is_unavailable_unless_ready_and_admin_only(
    admin: Client, technician: Client
) -> None:
    ready = _make_upload()
    assert technician.get(f"/api/policy-uploads/{ready.pk}/source").status_code == 403
    assert Client().get(f"/api/policy-uploads/{ready.pk}/source").status_code == 401
    ready.status = UploadStatus.INGESTING
    ready.save()
    assert _source(admin, ready).status_code == 404
    assert admin.get("/api/policy-uploads/9999/source").status_code == 404
    assert Clause.objects.count() == 0


def test_split_keeps_first_id_and_label_and_allocates_new_label(admin: Client) -> None:
    upload = _make_upload()
    first = _source(admin, upload).json()["result"]["clauses"][0]
    offset = TEXT.index("still")
    response = _post(
        admin, f"/api/policy-uploads/{upload.pk}/clauses/{first['id']}/split", {"offset": offset}
    )
    assert response.status_code == 200, response.content
    clauses = response.json()["result"]["clauses"]
    assert [c["label"] for c in clauses] == ["C1", "C4", "C2", "C3"]
    assert clauses[0]["id"] == first["id"] and clauses[0]["text"] == "Alpha clause one."
    assert clauses[1]["text"] == "still one."
    assert AuditEntry.objects.filter(command="clause.split").count() == 1


@pytest.mark.parametrize("where", ["start", "end", "outside"])
def test_split_at_edges_or_outside_is_validation(admin: Client, where: str) -> None:
    upload = _make_upload()
    clause = _source(admin, upload).json()["result"]["clauses"][1]
    offset = {"start": clause["char_start"], "end": clause["char_end"], "outside": 10_000}[where]
    response = _post(
        admin, f"/api/policy-uploads/{upload.pk}/clauses/{clause['id']}/split", {"offset": offset}
    )
    assert response.status_code == 422
    assert Clause.objects.count() == 3 and AuditEntry.objects.count() == 0


def test_merge_with_next_keeps_first_id_and_covers_the_gap(admin: Client) -> None:
    upload = _make_upload()
    first = _source(admin, upload).json()["result"]["clauses"][0]
    response = _post(admin, f"/api/policy-uploads/{upload.pk}/clauses/{first['id']}/merge-next")
    assert response.status_code == 200, response.content
    clauses = response.json()["result"]["clauses"]
    assert [c["label"] for c in clauses] == ["C1", "C3"]
    assert clauses[0]["id"] == first["id"]
    assert clauses[0]["text"] == "Alpha clause one.\nstill one.\n\nBeta clause two."
    # labels are never reused: the next split gets C4, not C2
    split = _post(
        admin,
        f"/api/policy-uploads/{upload.pk}/clauses/{clauses[1]['id']}/split",
        {"offset": clauses[1]["char_start"] + 6},
        key="k2",
    )
    assert "C4" in _labels(split) and "C2" not in _labels(split)


def test_merge_last_clause_is_validation(admin: Client) -> None:
    upload = _make_upload()
    last = _source(admin, upload).json()["result"]["clauses"][-1]
    assert (
        _post(admin, f"/api/policy-uploads/{upload.pk}/clauses/{last['id']}/merge-next").status_code
        == 422
    )


def test_linked_clauses_report_counts_and_block_boundary_edits(admin: Client) -> None:
    upload = _make_upload()
    clauses = _source(admin, upload).json()["result"]["clauses"]
    second = clauses[1]
    _link(upload, second["char_start"], second["char_end"], "rules")
    _link(upload, second["char_start"], second["char_end"], "questions")
    shown = _source(admin, upload).json()["result"]["clauses"]
    assert [c["link_count"] for c in shown] == [0, 2, 0]
    assert {(x["kind"], x["id"]) for x in shown[1]["linked"]} == {
        ("rule", "rules-1"),
        ("question", "questions-1"),
    }
    base = f"/api/policy-uploads/{upload.pk}/clauses"
    cases = [
        (f"{base}/{second['id']}/split", {"offset": second["char_start"] + 5}),
        (f"{base}/{second['id']}/merge-next", {}),
        (f"{base}/{clauses[0]['id']}/merge-next", {}),  # a neighbour merged into the linked clause
    ]
    for i, (path, body) in enumerate(cases):
        response = _post(admin, path, body, key=f"b{i}")
        assert response.status_code == 409, path
        error = response.json()["error"]
        assert error["code"] == "InUse"
        assert error["details"] == {"count": 2, "things": "rules and questions"}
    assert Clause.objects.count() == 3 and AuditEntry.objects.count() == 0


def test_replay_changes_nothing_twice(admin: Client) -> None:
    upload = _make_upload()
    first = _source(admin, upload).json()["result"]["clauses"][0]
    path = f"/api/policy-uploads/{upload.pk}/clauses/{first['id']}/merge-next"
    one = _post(admin, path)
    two = _post(admin, path)
    assert one.json() == two.json()
    assert (
        Clause.objects.count() == 2
        and AuditEntry.objects.filter(command="clause.merge").count() == 1
    )


def test_commands_are_admin_only(admin: Client, technician: Client) -> None:
    upload = _make_upload()
    first = _source(admin, upload).json()["result"]["clauses"][0]
    base = f"/api/policy-uploads/{upload.pk}/clauses/{first['id']}"
    assert _post(technician, f"{base}/merge-next").status_code == 403
    assert _post(technician, f"{base}/split", {"offset": 3}).status_code == 403
    assert _post(Client(), f"{base}/merge-next").status_code == 401


def test_clause_of_another_upload_is_not_found(admin: Client) -> None:
    upload = _make_upload()
    _source(admin, upload)
    other = Clause.objects.first()
    assert other is not None
    response = _post(admin, f"/api/policy-uploads/{upload.pk}/clauses/99999/merge-next")
    assert response.status_code == 422


def test_links_count_by_overlap_and_ignore_other_documents() -> None:
    from policies.clauses import Link, links_in, links_to

    links = [Link("rule", "a", 5, 10), Link("rule", "b", 15, 25), Link("question", "c", 40, 40)]
    assert [x.id for x in links_to(links, 0, 20)] == ["a", "b"]  # straddling counts
    assert [x.id for x in links_to(links, 30, 50)] == ["c"]
    assert links_to(links, 26, 39) == []
    rs = {
        "rules": [
            {"id": "x", "source_clause": {"document_id": "7", "char_start": 1, "char_end": 2}}
        ]
    }
    assert len(links_in(rs, 7)) == 1 and links_in(rs, 8) == []


def test_crlf_text_splits_at_blank_lines() -> None:
    assert len(logic.initial_spans("One.\r\n\r\nTwo.")) == 2


def test_other_document_link_does_not_block(admin: Client) -> None:
    upload = _make_upload()
    clauses = _source(admin, upload).json()["result"]["clauses"]
    version = PolicyVersion.objects.get(upload=upload)
    ref = {"document_id": 99999, "char_start": 0, "char_end": 5}
    version.rule_set = {"rules": [{"id": "r", "source_clause": ref}]}
    version.save()
    response = _post(
        admin, f"/api/policy-uploads/{upload.pk}/clauses/{clauses[0]['id']}/merge-next"
    )
    assert response.status_code == 200


def test_commands_on_non_ready_upload_are_validation(admin: Client) -> None:
    upload = _make_upload()
    first = _source(admin, upload).json()["result"]["clauses"][0]
    upload.status = UploadStatus.INGESTION_FAILED
    upload.save()
    assert (
        _post(
            admin, f"/api/policy-uploads/{upload.pk}/clauses/{first['id']}/merge-next"
        ).status_code
        == 422
    )
