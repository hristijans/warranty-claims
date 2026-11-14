from config.env import optional

from .base import *  # noqa: F403

# Local development runs over plain http; this is the only relaxation and prod rejects it.
if optional("DJANGO_INSECURE_COOKIES", "0") == "1":
    SESSION_COOKIE_SECURE = False
    CSRF_COOKIE_SECURE = False

_origins = optional("CSRF_TRUSTED_ORIGINS", "")
CSRF_TRUSTED_ORIGINS = [o.strip() for o in _origins.split(",") if o.strip()]
