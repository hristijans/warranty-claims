"""The ai Celery app: its own name, default queue and task-name prefix."""

from celery import Celery

from ai_service.config import CELERY_APP_NAME, QUEUE, broker_url

app = Celery(
    CELERY_APP_NAME,
    broker=broker_url(),
    include=["ai_service.extraction.tasks", "ai_service.drafting.tasks"],
)
app.conf.update(
    task_default_queue=QUEUE,
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    broker_connection_retry_on_startup=True,
    worker_prefetch_multiplier=1,
    task_time_limit=600,
    task_soft_time_limit=540,
    # Late acks redeliver after this long; keep it above the longest task.
    broker_transport_options={"visibility_timeout": 3600},
)
