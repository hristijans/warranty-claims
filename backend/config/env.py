import os

from django.core.exceptions import ImproperlyConfigured


def require(name: str) -> str:
    """Return a required environment variable or fail fast naming it."""
    value = os.environ.get(name)
    if value is None or value == "":
        raise ImproperlyConfigured(f"Required environment variable {name} is not set")
    return value


def optional(name: str, default: str) -> str:
    return os.environ.get(name) or default
