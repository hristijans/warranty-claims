from pathlib import Path

from .env import optional, require

BASE_DIR = Path(__file__).resolve().parent.parent

SECRET_KEY = require("DJANGO_SECRET_KEY")
DEBUG = optional("DJANGO_DEBUG", "0") == "1"
_hosts = optional("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1,backend")
ALLOWED_HOSTS = [h.strip() for h in _hosts.split(",") if h.strip()]

INSTALLED_APPS = [
    "django.contrib.contenttypes",
    "health",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.middleware.common.CommonMiddleware",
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

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
USE_TZ = True
TIME_ZONE = "UTC"
