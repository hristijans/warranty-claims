import os
from pathlib import Path

from config.env import optional, require

BASE_DIR = Path(__file__).resolve().parent.parent.parent

SECRET_KEY = require("DJANGO_SECRET_KEY")
DEBUG = optional("DJANGO_DEBUG", "0") == "1"
_hosts = optional("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1,backend")
ALLOWED_HOSTS = [h.strip() for h in _hosts.split(",") if h.strip()]

INSTALLED_APPS = [
    "django.contrib.contenttypes",
    "django.contrib.auth",
    "django.contrib.sessions",
    "ninja",
    "accounts",
    "commands",
    "catalog",
    "customers",
    "claims",
    "notifications",
    "policies",
    "evals",
    "health",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "HOST": require("POSTGRES_HOST"),
        "PORT": optional("POSTGRES_PORT", "5432"),
        "NAME": require("POSTGRES_DB"),
        "USER": require("POSTGRES_APP_USER"),
        "PASSWORD": require("POSTGRES_APP_PASSWORD"),
        "OPTIONS": {"connect_timeout": 3},
    }
}

AUTH_USER_MODEL = "accounts.User"

# Server-side session auth (cookie + CSRF), same-site behind a reverse proxy.
SESSION_ENGINE = "django.contrib.sessions.backends.db"
SESSION_COOKIE_AGE = int(optional("SESSION_COOKIE_AGE_SECONDS", "28800"))
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_HTTPONLY = False  # the SPA reads this cookie to send X-CSRFToken
CSRF_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SECURE = True

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
USE_TZ = True
TIME_ZONE = "UTC"
# Claims record their as-of date in the shop's local day.
SHOP_TIME_ZONE = os.environ.get("SHOP_TIME_ZONE", "UTC")

# Uploaded policy PDFs and extracted text live in Django-owned file storage.
MEDIA_ROOT = Path(optional("MEDIA_ROOT", str(BASE_DIR / "media")))
# The AI service calls internal endpoints with this shared token; empty disables them.
AI_SERVICE_TOKEN = optional("AI_SERVICE_TOKEN", "")
# Postgres role the AI service connects as; the migration grants it the ai_read views only.
AI_DB_ROLE = optional("POSTGRES_AI_USER", "ai_app")
# Signs the short-lived chat stream token the AI service verifies; empty disables minting.
CHAT_TOKEN_SECRET = optional("CHAT_TOKEN_SECRET", "")
CHAT_TOKEN_TTL_SECONDS = int(optional("CHAT_TOKEN_TTL_SECONDS", "300"))
# Broker the ai worker listens on; the backend only publishes to it.
AI_BROKER_URL = optional("AI_BROKER_URL", "")
# Off by default: extraction then ends in Ready for review exactly as before. When on, extraction
# hands the policy to the drafting agent and the policy stays Ingesting until drafting ends.
# The Builder's token for the evaluation pipeline endpoints; empty disables them.
EVAL_BUILDER_TOKEN = optional("EVAL_BUILDER_TOKEN", "")
POLICY_DRAFTING_ENABLED = optional("POLICY_DRAFTING_ENABLED", "") in ("1", "true", "yes")
# Extraction results carry the whole policy text as JSON (up to 5M characters).
DATA_UPLOAD_MAX_MEMORY_SIZE = 32 * 1024 * 1024
