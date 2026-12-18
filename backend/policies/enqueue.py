"""Send the extraction task to the AI service by name. This is a producer only: the backend runs
no Celery app of its own and never imports ai_service."""

from celery import Celery
from django.conf import settings

TASK_NAME = "ai.extract_policy"
QUEUE = "ai"

_producer: Celery | None = None


def _client() -> Celery:
    global _producer
    if _producer is None:
        url = settings.AI_BROKER_URL
        if not url:
            raise RuntimeError("AI_BROKER_URL is required to enqueue extraction")
        _producer = Celery("backend-producer", broker=url, set_as_current=False)
    return _producer


def send_extract_task(upload_id: int, attempt_id: int) -> None:
    _client().send_task(
        TASK_NAME, kwargs={"upload_id": upload_id, "attempt_id": attempt_id}, queue=QUEUE
    )


DRAFT_TASK_NAME = "ai.draft_policy"


def send_draft_task(upload_id: int, run_id: str, admin_id: str) -> None:
    _client().send_task(
        DRAFT_TASK_NAME,
        kwargs={"upload_id": upload_id, "run_id": run_id, "on_behalf_of": admin_id},
        queue=QUEUE,
    )
