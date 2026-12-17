"""Audit and monthly usage of AI model calls (Story 6.1)."""

from datetime import timedelta
from typing import Any

import pytest
from django.test import Client
from django.utils import timezone

from accounts.models import ROLE_ADMIN, User
from commands.models import AuditEntry

pytestmark = pytest.mark.django_db

TOKEN = {"Authorization": "Bearer test-service-token"}
BODY: dict[str, Any] = {
    "task": "chat_intake",
    "provider": "fake",
    "model": "fake-1",
    "prompt_id": "chat_intake.v1",
    "input_hash": "a" * 64,
    "output_hash": "b" * 64,
    "input_tokens": 10,
    "output_tokens": 5,
    "trace_id": "trace-1",
    "outcome": "ok",
}


def _post(body: dict[str, Any], key: str = "k1", headers: dict[str, str] | None = None) -> Any:
    return Client().post(
        "/api/internal/model-calls",
        body,
        content_type="application/json",
        headers={"Idempotency-Key": key, **(TOKEN if headers is None else headers)},
    )


def test_a_call_is_audited_without_prompt_text() -> None:
    response = _post(BODY)
    assert response.status_code == 200
    entry = AuditEntry.objects.get(command="model_call.record")
    assert entry.principal_kind == "service"
    assert entry.after is not None
    assert entry.after["prompt_id"] == "chat_intake.v1"
    assert entry.after["total_tokens"] == 15
    assert set(entry.after) >= {"input_hash", "output_hash", "trace_id", "model"}
    assert "prompt" not in {k for k in entry.after if k != "prompt_id"}


def test_replay_writes_one_entry() -> None:
    assert _post(BODY).status_code == 200
    assert _post(BODY).status_code == 200
    assert AuditEntry.objects.filter(command="model_call.record").count() == 1


def test_same_key_with_other_payload_is_refused() -> None:
    _post(BODY)
    assert _post({**BODY, "trace_id": "other"}).status_code == 409


def test_users_and_anonymous_callers_are_refused() -> None:
    assert _post(BODY, headers={}).status_code in (401, 403)
    admin = User.objects.create_user(username="a", password="pw-long-enough-1", role=ROLE_ADMIN)
    client = Client()
    client.force_login(admin)
    response = client.post(
        "/api/internal/model-calls",
        BODY,
        content_type="application/json",
        headers={"Idempotency-Key": "k"},
    )
    assert response.status_code in (401, 403)
    assert AuditEntry.objects.count() == 0


def test_bad_hash_is_a_validation_error() -> None:
    assert _post({**BODY, "input_hash": "short"}).status_code == 422


def _usage(task: str = "chat_intake") -> Any:
    return Client().get("/api/internal/model-usage", {"task": task}, headers=TOKEN)


def test_usage_sums_this_month_for_one_task() -> None:
    _post(BODY, key="a")
    _post({**BODY, "trace_id": "t2", "input_tokens": 100}, key="b")
    _post({**BODY, "task": "other", "trace_id": "t3"}, key="c")
    # an entry from a past month is not counted
    AuditEntry.objects.create(
        principal_kind="service",
        principal_id="ai_service",
        command="model_call.record",
        target_type="model_call",
        target_id="old",
        before=None,
        after={"task": "chat_intake", "total_tokens": 9999},
        idempotency_key="old",
        created_at=timezone.now() - timedelta(days=62),
    )
    body = _usage().json()
    assert body["total_tokens"] == 15 + 105
    assert body["month"] == timezone.now().strftime("%Y-%m")
    assert _usage("none").json()["total_tokens"] == 0


def test_usage_needs_the_service_token() -> None:
    assert Client().get("/api/internal/model-usage", {"task": "x"}).status_code in (401, 403)
