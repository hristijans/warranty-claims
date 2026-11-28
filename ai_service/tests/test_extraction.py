from pathlib import Path
from typing import Any

import httpx
import pytest

from ai_service.extraction import tasks
from ai_service.extraction.pdf import Empty, Unreadable, extract

FIXTURES = Path(__file__).parent / "fixtures"
YUASA = Path(__file__).parents[2] / "documents" / "Battery-testing-warranty-handling.pdf"


def test_real_policy_extracts_with_page_offsets() -> None:
    result = extract(YUASA.read_bytes())
    assert len(result.page_offsets) == 13
    assert result.page_offsets[0] == 0
    assert result.page_offsets == sorted(set(result.page_offsets))
    assert result.page_offsets[-1] < len(result.text)
    assert "\r" not in result.text
    assert "GS Yuasa warranty conditions" in result.text
    # an offset points at the first character of its page
    second = result.text[result.page_offsets[1] :].split("\n", 1)[0]
    assert second


def test_range_table_text_is_kept_in_order() -> None:
    text = extract((FIXTURES / "range-table.pdf").read_bytes()).text
    assert "12.40 - 12.60 V" in text
    assert text.index("12.40 - 12.60") < text.index("12.60 - 12.80") < text.index("Below 12.40")
    assert "Exclusions: abuse" in text


def test_image_only_pdf_is_empty() -> None:
    with pytest.raises(Empty):
        extract((FIXTURES / "image-only.pdf").read_bytes())


@pytest.mark.parametrize("name", ["corrupt.pdf", "locked.pdf"])
def test_corrupt_and_locked_pdfs_are_unreadable(name: str) -> None:
    with pytest.raises(Unreadable):
        extract((FIXTURES / name).read_bytes())


def test_not_a_pdf_is_unreadable() -> None:
    with pytest.raises(Unreadable):
        extract(b"hello")


class FakeClient:
    def __init__(self, data: bytes) -> None:
        self.data = data
        self.reports: list[dict[str, Any]] = []

    def download(self, attempt_id: int) -> bytes:
        return self.data

    def report(self, upload_id: int, attempt_id: int, body: dict[str, Any]) -> None:
        self.reports.append(body)


@pytest.mark.parametrize(
    ("fixture", "outcome", "reason"),
    [
        ("range-table.pdf", "success", None),
        ("image-only.pdf", "failed", "empty"),
        ("corrupt.pdf", "failed", "unreadable"),
        ("locked.pdf", "failed", "unreadable"),
    ],
)
def test_run_reports_each_outcome(fixture: str, outcome: str, reason: str | None) -> None:
    client = FakeClient((FIXTURES / fixture).read_bytes())
    tasks.run(1, 2, client)  # type: ignore[arg-type]
    (report,) = client.reports
    assert report["outcome"] == outcome
    assert report.get("reason") == reason
    if outcome == "success":
        assert report["text"] and report["page_offsets"][0] == 0


def test_client_calls_backend_with_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BACKEND_URL", "http://backend")
    monkeypatch.setenv("AI_SERVICE_TOKEN", "tok")
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path.endswith("download-url"):
            return httpx.Response(200, json={"ok": True, "result": {"path": "/api/internal/f/x"}})
        if request.url.path.startswith("/api/internal/f/"):
            return httpx.Response(200, content=b"%PDF-bytes")
        return httpx.Response(200, json={"ok": True})

    from ai_service.extraction.client import BackendClient

    client = BackendClient(transport=httpx.MockTransport(handler))
    assert client.download(7) == b"%PDF-bytes"
    client.report(1, 7, {"outcome": "failed", "reason": "error"})
    assert all(r.headers["Authorization"] == "Bearer tok" for r in seen)
    assert seen[-1].url.path == "/api/internal/extraction-results"


def test_missing_config_fails_loudly(monkeypatch: pytest.MonkeyPatch) -> None:
    from ai_service.config import backend_url, service_token

    monkeypatch.delenv("BACKEND_URL", raising=False)
    monkeypatch.delenv("AI_SERVICE_TOKEN", raising=False)
    with pytest.raises(RuntimeError):
        backend_url()
    with pytest.raises(RuntimeError):
        service_token()


def _status_error(code: int) -> httpx.HTTPStatusError:
    request = httpx.Request("POST", "http://backend/x")
    return httpx.HTTPStatusError(
        "e", request=request, response=httpx.Response(code, request=request)
    )


class _Boom:
    def __init__(self, error: Exception) -> None:
        self.error = error
        self.reports: list[dict[str, Any]] = []

    def download(self, attempt_id: int) -> bytes:
        raise self.error

    def report(self, upload_id: int, attempt_id: int, body: dict[str, Any]) -> None:
        self.reports.append(body)

    def close(self) -> None:
        pass


def _run_task(monkeypatch: pytest.MonkeyPatch, client: _Boom, retries: int) -> None:
    monkeypatch.setattr(tasks, "BackendClient", lambda: client)
    from celery.exceptions import Retry

    task = tasks.extract_policy

    def fake_retry(*args: Any, **kwargs: Any) -> Retry:
        return Retry("retry", kwargs.get("exc"))

    monkeypatch.setattr(task, "retry", fake_retry)
    task.push_request(retries=retries)
    try:
        task.run(1, 2)
    finally:
        task.pop_request()


def test_client_error_is_terminal_and_not_reported(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _Boom(_status_error(422))
    _run_task(monkeypatch, client, retries=0)
    assert client.reports == []


def test_server_error_retries_then_reports_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    from celery.exceptions import Retry

    client = _Boom(_status_error(503))
    with pytest.raises(Retry):
        _run_task(monkeypatch, client, retries=0)
    assert client.reports == []
    _run_task(monkeypatch, client, retries=tasks.MAX_RETRIES)
    assert client.reports == [{"outcome": "failed", "reason": "error"}]


def test_crash_reports_error(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _Boom(RuntimeError("bug"))
    _run_task(monkeypatch, client, retries=0)
    assert client.reports == [{"outcome": "failed", "reason": "error"}]


def test_min_text_constant_matches_backend() -> None:
    from ai_service.extraction.pdf import MIN_NON_WHITESPACE

    assert MIN_NON_WHITESPACE == 100
