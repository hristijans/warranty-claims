"""The backend publishes by name; a drift from the worker's name or queue would fail silently."""

import os

os.environ.setdefault("AI_BROKER_URL", "memory://")

from ai_service.celery_app import app  # noqa: E402
from ai_service.config import QUEUE  # noqa: E402
from policies import enqueue  # noqa: E402


def test_backend_publishes_the_task_and_queue_the_worker_consumes() -> None:
    import ai_service.extraction.tasks  # noqa: F401

    assert enqueue.TASK_NAME in app.tasks
    assert enqueue.QUEUE == QUEUE == app.conf.task_default_queue
