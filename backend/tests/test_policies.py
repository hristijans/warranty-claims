from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client

from accounts.models import ROLE_ADMIN, ROLE_TECHNICIAN, User
from catalog.models import BatteryType, Brand, Category
from commands.models import AuditEntry
from policies import enqueue, storage
from policies.models import (
    AttemptStatus,
    Policy,
    PolicyUpload,
    PolicyVersion,
    UploadAttempt,
    UploadStatus,
)

pytestmark = pytest.mark.django_db

PASSWORD = "correct-horse-battery"
TOKEN = "test-service-token"
PDF = b"%PDF-1.7\n%fake but starts like a pdf\n"
LONG_TEXT = ("Warranty covers manufacturing defects for twelve months. " * 4).strip()


@pytest.fixture(autouse=True)
def _storage(settings: Any, tmp_path: Path) -> None:
    settings.MEDIA_ROOT = tmp_path


@pytest.fixture
def sent(monkeypatch: pytest.MonkeyPatch) -> list[tuple[int, int]]:
    calls: list[tuple[int, int]] = []
    monkeypatch.setattr(enqueue, "send_extract_task", lambda u, a: calls.append((u, a)))
    return calls


def _client(role: str) -> Client:
    user = User.objects.create_user(username=f"u-{role}", password=PASSWORD, role=role)
    client = Client()
    client.force_login(user)
    return client


@pytest.fixture
def admin() -> Client:
    return _client(ROLE_ADMIN)


@pytest.fixture
def technician() -> Client:
    return _client(ROLE_TECHNICIAN)


@pytest.fixture
def category() -> Category:
    category: Category = Category.objects.get_or_create(name="Batteries")[0]
    return category


@pytest.fixture
def brand() -> Brand:
    brand: Brand = Brand.objects.create(name="Yuasa")
    return brand


@pytest.fixture
def types(brand: Brand, category: Category) -> list[BatteryType]:
    return [
        BatteryType.objects.create(name=n, brand=brand, category=category) for n in ("N40", "N50")
    ]


def _upload(
    client: Client,
    brand: Brand,
    types: list[BatteryType],
    *,
    data: bytes = PDF,
    key: str | None = "k1",
    type_ids: list[str] | None = None,
) -> Any:
    body = {
        "brand_id": str(brand.pk),
        "battery_type_ids": type_ids if type_ids is not None else [str(t.pk) for t in types],
        "file": SimpleUploadedFile("policy.pdf", data, content_type="application/pdf"),
    }
    headers = {"HTTP_IDEMPOTENCY_KEY": key} if key else {}
    return client.post("/api/policy-uploads", body, **headers)


def _service(client: Client, method: str, path: str, **kw: Any) -> Any:
    kw.setdefault("HTTP_AUTHORIZATION", f"Bearer {TOKEN}")
    return getattr(client, method)(path, **kw)


def _result(client: Client, upload_id: str, attempt_id: int, **fields: Any) -> Any:
    payload = {"upload_id": int(upload_id), "attempt_id": attempt_id, **fields}
    return _service(
        client,
        "post",
        "/api/internal/extraction-results",
        data=payload,
        content_type="application/json",
    )


def _create(admin: Client, brand: Brand, types: list[BatteryType]) -> tuple[str, UploadAttempt]:
    response = _upload(admin, brand, types)
    assert response.status_code == 200, response.content
    upload_id = response.json()["result"]["id"]
    return upload_id, UploadAttempt.objects.get(upload_id=upload_id)


def test_create_stores_audits_and_enqueues(
    admin: Client,
    brand: Brand,
    types: list[BatteryType],
    sent: list[tuple[int, int]],
    django_capture_on_commit_callbacks: Callable[..., Any],
) -> None:
    with django_capture_on_commit_callbacks(execute=True):
        response = _upload(admin, brand, types)
    assert response.status_code == 200, response.content
    result = response.json()["result"]
    assert result["status"] == "ingesting"
    assert result["openable"] is False
    assert [t["name"] for t in result["battery_types"]] == ["N40", "N50"]
    upload = PolicyUpload.objects.get()
    attempt = upload.attempts.get()
    assert sent == [(upload.pk, attempt.pk)]
    assert Policy.objects.count() == 0 and PolicyVersion.objects.count() == 0
    assert attempt.file.read() == PDF
    audit = AuditEntry.objects.get(command="policy_upload.create")
    assert audit.after["content_hash"] == storage.sha256(PDF)
    assert PDF.decode(errors="ignore") not in str(audit.after)


def test_replay_creates_nothing_new(admin: Client, brand: Brand, types: list[BatteryType]) -> None:
    first = _upload(admin, brand, types)
    second = _upload(admin, brand, types)
    assert first.json() == second.json()
    assert PolicyUpload.objects.count() == 1 and UploadAttempt.objects.count() == 1


def test_roles(technician: Client, brand: Brand, types: list[BatteryType]) -> None:
    assert _upload(technician, brand, types).status_code == 403
    assert _upload(Client(), brand, types).status_code == 401
    assert technician.get("/api/policy-uploads").status_code == 403
    assert Client().get("/api/policy-uploads").status_code == 401
    assert PolicyUpload.objects.count() == 0 and AuditEntry.objects.count() == 0


@pytest.mark.parametrize(
    "data", [b"not a pdf at all", b"", PDF + b"x" * (storage.MAX_PDF_BYTES + 1)]
)
def test_bad_files_are_rejected(
    admin: Client, brand: Brand, types: list[BatteryType], data: bytes
) -> None:
    response = _upload(admin, brand, types, data=data)
    assert response.status_code == 422
    assert PolicyUpload.objects.count() == 0 and UploadAttempt.objects.count() == 0


def test_bad_brand_and_types(
    admin: Client, brand: Brand, types: list[BatteryType], category: Category
) -> None:
    other = Brand.objects.create(name="Bosch")
    foreign = BatteryType.objects.create(name="S4", brand=other, category=category)
    second = Category.objects.create(name="Tools")
    odd = BatteryType.objects.create(name="X1", brand=brand, category=second)
    gone = BatteryType.objects.create(name="Old", brand=brand, category=category)
    from django.utils import timezone

    gone.deleted_at = timezone.now()
    gone.save()
    for ids in (
        [],
        [str(foreign.pk)],
        [str(types[0].pk), str(odd.pk)],
        [str(gone.pk)],
        ["abc"],
        ["999999"],
    ):
        assert _upload(admin, brand, types, type_ids=ids).status_code == 422, ids
    assert _upload(admin, Brand(pk=999999), types).status_code == 422
    assert PolicyUpload.objects.count() == 0


def test_download_url_requires_service_token(
    admin: Client, brand: Brand, types: list[BatteryType], sent: list[tuple[int, int]]
) -> None:
    upload_id, attempt = _create(admin, brand, types)
    path = f"/api/internal/policy-attempts/{attempt.pk}/download-url"
    headers = {"HTTP_IDEMPOTENCY_KEY": "d1"}
    assert Client().post(path, **headers).status_code == 401
    assert Client().post(path, HTTP_AUTHORIZATION="Bearer wrong", **headers).status_code == 401
    assert admin.post(path, **headers).status_code == 403  # a user session is refused
    ok = _service(Client(), "post", path, **headers)
    assert ok.status_code == 200
    token_path = ok.json()["result"]["path"]
    assert b"".join(Client().get(token_path).streaming_content) == PDF
    assert Client().get(token_path + "tampered").status_code == 404


def test_service_cannot_call_user_commands(brand: Brand, types: list[BatteryType]) -> None:
    response = Client().post(
        "/api/policy-uploads",
        {"brand_id": str(brand.pk)},
        HTTP_AUTHORIZATION=f"Bearer {TOKEN}",
        HTTP_IDEMPOTENCY_KEY="k",
    )
    assert response.status_code == 401


def test_service_endpoints_fail_closed_without_configured_token(
    settings: Any, admin: Client, brand: Brand, types: list[BatteryType]
) -> None:
    _, attempt = _create(admin, brand, types)
    settings.AI_SERVICE_TOKEN = ""
    response = Client().post(
        f"/api/internal/policy-attempts/{attempt.pk}/download-url",
        HTTP_AUTHORIZATION="Bearer ",
        HTTP_IDEMPOTENCY_KEY="d",
    )
    assert response.status_code == 401


def test_success_creates_policy_and_draft_version_once(
    admin: Client, brand: Brand, types: list[BatteryType], sent: list[tuple[int, int]]
) -> None:
    upload_id, attempt = _create(admin, brand, types)
    offsets = [0, 60]
    text = LONG_TEXT.replace("Warranty", "Warranty\r\n", 1) + "\n" + LONG_TEXT
    response = _result(
        Client(), upload_id, attempt.pk, outcome="success", text=text, page_offsets=[0, 10]
    )
    assert response.status_code == 200, response.content
    assert response.json()["result"]["status"] == "ready_for_review"
    again = _result(
        Client(), upload_id, attempt.pk, outcome="success", text=text, page_offsets=[0, 10]
    )
    assert again.status_code == 200
    attempt.refresh_from_db()
    assert attempt.status == AttemptStatus.SUCCEEDED
    assert attempt.page_offsets == [0, 10]
    assert "\r" not in attempt.text_file.read().decode()
    version = PolicyVersion.objects.get()
    assert version.status == "draft" and version.parent_version is None
    assert version.rule_set["schema_version"] == 1
    assert sorted(t.name for t in version.battery_types.all()) == ["N40", "N50"]
    audit = AuditEntry.objects.get(command="policy_upload.report_extraction")
    assert audit.principal_kind == "service"
    assert Policy.objects.count() == 1
    assert admin.get("/api/policy-uploads").json()["result"][0]["openable"] is True
    _ = offsets


@pytest.mark.parametrize(
    ("fields", "reason"),
    [
        ({"outcome": "failed", "reason": "unreadable"}, "unreadable"),
        ({"outcome": "failed", "reason": "error"}, "error"),
        ({"outcome": "success", "text": "   short   ", "page_offsets": [0]}, "empty"),
        ({"outcome": "success", "text": None}, "empty"),
        ({"outcome": "success", "text": LONG_TEXT, "page_offsets": [5, 9]}, "error"),
        ({"outcome": "success", "text": LONG_TEXT, "page_offsets": [0, 0]}, "error"),
    ],
)
def test_failures_create_no_draft(
    admin: Client,
    brand: Brand,
    types: list[BatteryType],
    sent: list[tuple[int, int]],
    fields: dict[str, Any],
    reason: str,
) -> None:
    upload_id, attempt = _create(admin, brand, types)
    response = _result(Client(), upload_id, attempt.pk, **fields)
    assert response.status_code == 200
    upload = PolicyUpload.objects.get()
    assert upload.status == UploadStatus.INGESTION_FAILED
    attempt.refresh_from_db()
    assert attempt.failure_reason == reason
    assert not attempt.text_file
    assert Policy.objects.count() == 0 and PolicyVersion.objects.count() == 0
    row = admin.get("/api/policy-uploads").json()["result"][0]
    assert row["openable"] is False and row["failure_message"]


def test_result_needs_service_principal(
    admin: Client, brand: Brand, types: list[BatteryType]
) -> None:
    upload_id, attempt = _create(admin, brand, types)
    body = {"upload_id": int(upload_id), "attempt_id": attempt.pk, "outcome": "failed"}
    assert (
        Client()
        .post("/api/internal/extraction-results", body, content_type="application/json")
        .status_code
        == 401
    )
    assert (
        admin.post(
            "/api/internal/extraction-results", body, content_type="application/json"
        ).status_code
        == 403
    )
    assert PolicyUpload.objects.get().status == UploadStatus.INGESTING


def test_reupload_keeps_history_and_creates_draft_once(
    admin: Client,
    brand: Brand,
    types: list[BatteryType],
    sent: list[tuple[int, int]],
    django_capture_on_commit_callbacks: Callable[..., Any],
) -> None:
    upload_id, first = _create(admin, brand, types)
    path = f"/api/policy-uploads/{upload_id}/reupload"
    bad = SimpleUploadedFile("again.pdf", PDF, content_type="application/pdf")
    # not failed yet: refused
    assert admin.post(path, {"file": bad}, HTTP_IDEMPOTENCY_KEY="r0").status_code == 422
    _result(Client(), upload_id, first.pk, outcome="failed", reason="unreadable")
    sent.clear()
    again = SimpleUploadedFile("again.pdf", PDF + b"2", content_type="application/pdf")
    with django_capture_on_commit_callbacks(execute=True):
        response = admin.post(path, {"file": again}, HTTP_IDEMPOTENCY_KEY="r1")
    assert response.status_code == 200, response.content
    result = response.json()["result"]
    assert result["status"] == "ingesting"
    assert [a["number"] for a in result["attempts"]] == [2, 1]
    second = UploadAttempt.objects.get(upload_id=upload_id, number=2)
    assert sent == [(int(upload_id), second.pk)]
    # a late result for the superseded attempt changes nothing
    stale = _result(
        Client(), upload_id, first.pk, outcome="success", text=LONG_TEXT, page_offsets=[0]
    )
    assert stale.json()["result"]["status"] == "ingesting"
    assert PolicyVersion.objects.count() == 0
    _result(Client(), upload_id, second.pk, outcome="success", text=LONG_TEXT, page_offsets=[0])
    assert PolicyVersion.objects.count() == 1
    done = admin.post(path, {"file": again}, HTTP_IDEMPOTENCY_KEY="r2")
    assert done.status_code == 422  # a ready upload has no re-upload


def test_in_use_blocks_brand_and_type_delete(
    admin: Client, brand: Brand, types: list[BatteryType]
) -> None:
    _create(admin, brand, types)
    assert admin.delete(f"/api/brands/{brand.pk}", HTTP_IDEMPOTENCY_KEY="d1").status_code == 409
    response = admin.delete(f"/api/battery-types/{types[0].pk}", HTTP_IDEMPOTENCY_KEY="d2")
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "InUse"


def test_service_commands_replay_without_a_second_effect(
    admin: Client, brand: Brand, types: list[BatteryType], sent: list[tuple[int, int]]
) -> None:
    upload_id, attempt = _create(admin, brand, types)
    path = f"/api/internal/policy-attempts/{attempt.pk}/download-url"
    first = _service(Client(), "post", path, HTTP_IDEMPOTENCY_KEY="same")
    assert _service(Client(), "post", path, HTTP_IDEMPOTENCY_KEY="same").json() == first.json()
    fields: dict[str, Any] = {"outcome": "success", "text": LONG_TEXT, "page_offsets": [0]}
    one = _result(Client(), upload_id, attempt.pk, **fields)
    two = _result(Client(), upload_id, attempt.pk, **fields)
    assert one.json() == two.json()
    assert PolicyVersion.objects.count() == 1
    assert AuditEntry.objects.filter(command="policy_upload.report_extraction").count() == 1


def test_stale_failed_result_does_not_flip_a_new_attempt(
    admin: Client, brand: Brand, types: list[BatteryType], sent: list[tuple[int, int]]
) -> None:
    upload_id, first = _create(admin, brand, types)
    _result(Client(), upload_id, first.pk, outcome="failed", reason="unreadable")
    admin.post(
        f"/api/policy-uploads/{upload_id}/reupload",
        {"file": SimpleUploadedFile("b.pdf", PDF + b"3", content_type="application/pdf")},
        HTTP_IDEMPOTENCY_KEY="r1",
    )
    late = _result(Client(), upload_id, first.pk, outcome="failed", reason="error")
    assert late.json()["result"]["status"] == "ingesting"
    assert PolicyUpload.objects.get().status == UploadStatus.INGESTING
    first.refresh_from_db()
    assert first.failure_reason == "unreadable"  # history is untouched
    assert first.file.read() == PDF


def test_bad_reupload_file_changes_nothing(
    admin: Client, brand: Brand, types: list[BatteryType], sent: list[tuple[int, int]]
) -> None:
    upload_id, first = _create(admin, brand, types)
    _result(Client(), upload_id, first.pk, outcome="failed", reason="empty")
    bad = SimpleUploadedFile("x.pdf", b"nope", content_type="application/pdf")
    response = admin.post(
        f"/api/policy-uploads/{upload_id}/reupload", {"file": bad}, HTTP_IDEMPOTENCY_KEY="r9"
    )
    assert response.status_code == 422
    assert PolicyUpload.objects.get().status == UploadStatus.INGESTION_FAILED
    assert UploadAttempt.objects.count() == 1


def test_enqueue_failure_fails_the_attempt_so_it_can_be_retried(
    admin: Client,
    brand: Brand,
    types: list[BatteryType],
    monkeypatch: pytest.MonkeyPatch,
    django_capture_on_commit_callbacks: Callable[..., Any],
) -> None:
    def boom(upload_id: int, attempt_id: int) -> None:
        raise ConnectionError("broker down")

    monkeypatch.setattr(enqueue, "send_extract_task", boom)
    with django_capture_on_commit_callbacks(execute=True):
        assert _upload(admin, brand, types).status_code == 200
    upload = PolicyUpload.objects.get()
    assert upload.status == UploadStatus.INGESTION_FAILED
    assert upload.attempts.get().failure_reason == "error"


def test_download_link_only_works_while_ingesting(
    admin: Client, brand: Brand, types: list[BatteryType], sent: list[tuple[int, int]]
) -> None:
    upload_id, attempt = _create(admin, brand, types)
    path = f"/api/internal/policy-attempts/{attempt.pk}/download-url"
    link = _service(Client(), "post", path, HTTP_IDEMPOTENCY_KEY="a").json()["result"]["path"]
    _result(Client(), upload_id, attempt.pk, outcome="failed", reason="error")
    assert Client().get(link).status_code == 404
    done = _service(Client(), "post", path, HTTP_IDEMPOTENCY_KEY="b")
    assert done.status_code == 422


def test_download_link_expires(
    admin: Client,
    brand: Brand,
    types: list[BatteryType],
    sent: list[tuple[int, int]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, attempt = _create(admin, brand, types)
    link = storage.signed_file_path(attempt.pk)
    monkeypatch.setattr(storage, "URL_MAX_AGE_SECONDS", -1)
    assert Client().get(link).status_code == 404


def test_success_stores_normalized_text_offsets_and_audit(
    admin: Client, brand: Brand, types: list[BatteryType], sent: list[tuple[int, int]]
) -> None:
    upload_id, attempt = _create(admin, brand, types)
    raw = "Café warranty.\r\n" + LONG_TEXT
    _result(Client(), upload_id, attempt.pk, outcome="success", text=raw, page_offsets=[0, 20])
    attempt.refresh_from_db()
    stored = attempt.text_file.read().decode()
    assert stored == "Café warranty.\n" + LONG_TEXT
    assert attempt.page_offsets == [0, 20]
    after = AuditEntry.objects.get(command="policy_upload.report_extraction").after
    assert after["characters"] == len(stored) and after["attempt"] == 1
    assert after["policy_version_id"] == PolicyVersion.objects.get().pk


@pytest.mark.parametrize(("count", "ok"), [(99, False), (100, True)])
def test_text_length_boundary(
    admin: Client,
    brand: Brand,
    types: list[BatteryType],
    sent: list[tuple[int, int]],
    count: int,
    ok: bool,
) -> None:
    upload_id, attempt = _create(admin, brand, types)
    _result(Client(), upload_id, attempt.pk, outcome="success", text="a" * count, page_offsets=[0])
    assert (PolicyVersion.objects.count() == 1) is ok
    expected = "ready_for_review" if ok else "ingestion_failed"
    assert PolicyUpload.objects.get().status == expected


def test_failure_messages_are_the_closed_copy(
    admin: Client, brand: Brand, types: list[BatteryType], sent: list[tuple[int, int]]
) -> None:
    upload_id, attempt = _create(admin, brand, types)
    _result(Client(), upload_id, attempt.pk, outcome="failed", reason="empty")
    row = admin.get("/api/policy-uploads").json()["result"][0]
    assert row["failure_message"] == "No text found. Scanned PDFs are not supported."
    audit = AuditEntry.objects.get(command="policy_upload.report_extraction")
    assert audit.after["reason"] == "empty" and audit.principal_kind == "service"


def test_type_changed_after_upload_fails_instead_of_guessing(
    admin: Client, brand: Brand, types: list[BatteryType], sent: list[tuple[int, int]]
) -> None:
    upload_id, attempt = _create(admin, brand, types)
    other = Category.objects.create(name="Elsewhere")
    BatteryType.objects.filter(pk=types[0].pk).update(category=other)
    _result(Client(), upload_id, attempt.pk, outcome="success", text=LONG_TEXT, page_offsets=[0])
    assert PolicyUpload.objects.get().status == UploadStatus.INGESTION_FAILED
    assert PolicyVersion.objects.count() == 0


def test_get_one_upload_and_missing(
    admin: Client,
    technician: Client,
    brand: Brand,
    types: list[BatteryType],
    sent: list[tuple[int, int]],
) -> None:
    upload_id, _ = _create(admin, brand, types)
    assert admin.get(f"/api/policy-uploads/{upload_id}").json()["result"]["id"] == upload_id
    assert technician.get(f"/api/policy-uploads/{upload_id}").status_code == 403
    assert admin.get("/api/policy-uploads/99999").status_code == 404
