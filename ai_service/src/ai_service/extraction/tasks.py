"""ai.extract_policy: fetch the stored PDF, extract text, report the result to the backend."""

import logging
from typing import Any

import httpx

from ai_service.celery_app import app
from ai_service.extraction.client import BackendClient
from ai_service.extraction.pdf import Empty, Unreadable, extract

log = logging.getLogger(__name__)

MAX_RETRIES = 3


def run(upload_id: int, attempt_id: int, client: BackendClient) -> None:
    data = client.download(attempt_id)
    try:
        result = extract(data)
    except Unreadable:
        client.report(upload_id, attempt_id, {"outcome": "failed", "reason": "unreadable"})
        return
    except Empty:
        client.report(upload_id, attempt_id, {"outcome": "failed", "reason": "empty"})
        return
    client.report(
        upload_id,
        attempt_id,
        {"outcome": "success", "text": result.text, "page_offsets": result.page_offsets},
    )


@app.task(
    name="ai.extract_policy",
    bind=True,
    max_retries=MAX_RETRIES,
    acks_late=True,
)
def extract_policy(self, upload_id: int, attempt_id: int) -> None:  # type: ignore[no-untyped-def]
    client = BackendClient()
    try:
        run(upload_id, attempt_id, client)
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code < 500:
            log.error("backend refused attempt %s: %s", attempt_id, exc.response.status_code)
            return  # a 4xx will not change on retry (stale attempt, bad token)
        _retry_or_fail(self, exc, client, upload_id, attempt_id)
    except httpx.HTTPError as exc:
        _retry_or_fail(self, exc, client, upload_id, attempt_id)
    except Exception:
        log.exception("extraction crashed for attempt %s", attempt_id)
        _report_error(client, upload_id, attempt_id)
    finally:
        client.close()


def _report_error(client: BackendClient, upload_id: int, attempt_id: int) -> None:
    try:
        client.report(upload_id, attempt_id, {"outcome": "failed", "reason": "error"})
    except httpx.HTTPError:
        log.error("could not report failure for attempt %s", attempt_id)


def _retry_or_fail(
    task: Any, exc: Exception, client: BackendClient, upload_id: int, attempt_id: int
) -> None:
    if task.request.retries < MAX_RETRIES:
        raise task.retry(exc=exc, countdown=2 ** (task.request.retries + 1)) from exc
    log.error("extraction transport failed for attempt %s", attempt_id)
    _report_error(client, upload_id, attempt_id)
