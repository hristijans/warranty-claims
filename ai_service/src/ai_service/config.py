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


def backend_url() -> str:
    url = os.environ.get("BACKEND_URL")
    if not url:
        raise RuntimeError("BACKEND_URL is required")
    return url.rstrip("/")


def service_token() -> str:
    token = os.environ.get("AI_SERVICE_TOKEN")
    if not token:
        raise RuntimeError("AI_SERVICE_TOKEN is required")
    return token
