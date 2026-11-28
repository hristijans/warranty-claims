"""Environment-driven settings. Secrets and URLs come from the environment, never defaults."""

import os

TASK_PREFIX = "ai."
QUEUE = "ai"
CELERY_APP_NAME = "ai"


def broker_url() -> str:
    """Valkey broker with this service's own database index (the backend uses another)."""
    url = os.environ.get("AI_BROKER_URL")
    if not url:
        raise RuntimeError("AI_BROKER_URL is required")
    return url
