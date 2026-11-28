"""The ai Celery app: its own name, default queue and task-name prefix."""

import os

from celery import Celery

from ai_service.config import CELERY_APP_NAME, QUEUE

app = Celery(
    CELERY_APP_NAME,
    broker=os.environ.get("AI_BROKER_URL", "memory://"),
    include=["ai_service.extraction.tasks"],
)
app.conf.update(
    task_default_queue=QUEUE,
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    broker_connection_retry_on_startup=True,
    worker_prefetch_multiplier=1,
)
