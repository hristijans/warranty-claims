from django.core.exceptions import ImproperlyConfigured

from config.env import optional, require

from .base import *  # noqa: F403
from .base import CSRF_COOKIE_SAMESITE, SESSION_COOKIE_SAMESITE

if optional("DJANGO_INSECURE_COOKIES", "0") != "0":
    raise ImproperlyConfigured("DJANGO_INSECURE_COOKIES is not allowed in production")

DEBUG = False
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
CSRF_TRUSTED_ORIGINS = [o.strip() for o in require("CSRF_TRUSTED_ORIGINS").split(",") if o.strip()]

if SESSION_COOKIE_SAMESITE != "Lax" or CSRF_COOKIE_SAMESITE != "Lax":
    raise ImproperlyConfigured("SESSION_COOKIE_SAMESITE and CSRF_COOKIE_SAMESITE must be Lax")
if not CSRF_TRUSTED_ORIGINS or not all(o.startswith("https://") for o in CSRF_TRUSTED_ORIGINS):
    raise ImproperlyConfigured("CSRF_TRUSTED_ORIGINS must be non-empty and https only")
