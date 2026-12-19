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


def database_conninfo() -> str:
    """Connection string for the AI database role: customer-free views and checkpoints only."""
    env = os.environ
    missing = [
        n
        for n in ("POSTGRES_HOST", "POSTGRES_DB", "POSTGRES_AI_USER", "POSTGRES_AI_PASSWORD")
        if not env.get(n)
    ]
    if missing:
        raise RuntimeError(f"{', '.join(missing)} required")
    return (
        f"host={env['POSTGRES_HOST']} port={env.get('POSTGRES_PORT', '5432')} "
        f"dbname={env['POSTGRES_DB']} user={env['POSTGRES_AI_USER']} "
        f"password={env['POSTGRES_AI_PASSWORD']} connect_timeout=3 "
        # The checkpoint library names its tables unqualified; they live in the ai schema.
        "options=-csearch_path=ai"
    )


def database_configured() -> bool:
    return bool(os.environ.get("POSTGRES_AI_USER") and os.environ.get("POSTGRES_HOST"))


def ollama_base_url() -> str | None:
    return os.environ.get("OLLAMA_BASE_URL") or None


def max_output_retries() -> int:
    return int(os.environ.get("AI_MODEL_MAX_RETRIES", "2"))


def chat_token_secret() -> str:
    return os.environ.get("CHAT_TOKEN_SECRET", "")


def drafting_mode() -> str:
    """`full` sends the whole policy to the agent; `rag` gives it a clause search instead."""
    mode = os.environ.get("AI_DRAFT_MODE", "full")
    if mode not in ("full", "rag"):
        raise RuntimeError("AI_DRAFT_MODE must be 'full' or 'rag'")
    return mode


def eval_builder_token() -> str:
    token = os.environ.get("EVAL_BUILDER_TOKEN")
    if not token:
        raise RuntimeError("EVAL_BUILDER_TOKEN is required")
    return token
