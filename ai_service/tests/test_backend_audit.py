import json

import httpx
import pytest

from ai_service.models.audit import BackendAudit
from ai_service.models.errors import AuditUnavailable


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BACKEND_URL", "http://backend")
    monkeypatch.setenv("AI_SERVICE_TOKEN", "tok")


@pytest.mark.anyio
async def test_record_posts_with_token_and_idempotency_key() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"ok": True, "result": {"recorded": True}})

    audit = BackendAudit(transport=httpx.MockTransport(handler))
    await audit.record("k1", {"task": "chat_intake"})
    assert seen[0].headers["Authorization"] == "Bearer tok"
    assert seen[0].headers["Idempotency-Key"] == "k1"
    assert json.loads(seen[0].content) == {"task": "chat_intake"}
    await audit.aclose()


@pytest.mark.anyio
async def test_usage_is_read_and_failures_become_audit_unavailable() -> None:
    ok = BackendAudit(
        transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"total_tokens": 42}))
    )
    assert await ok.month_tokens("chat_intake") == 42
    down = BackendAudit(transport=httpx.MockTransport(lambda r: httpx.Response(503)))
    with pytest.raises(AuditUnavailable):
        await down.month_tokens("chat_intake")
    with pytest.raises(AuditUnavailable):
        await down.record("k", {})
