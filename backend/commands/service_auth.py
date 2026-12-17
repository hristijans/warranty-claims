"""Authentication for calls from the AI service: a shared bearer token, never a user session."""

import hmac
from typing import Any

from django.conf import settings
from django.http import HttpRequest

from accounts.errors import ForbiddenPrincipal

from .principal import KIND_SERVICE, Principal

SERVICE_ID = "ai_service"


class ServiceTokenAuth:
    """Ninja auth callable. Fails closed when no token is configured."""

    def __call__(self, request: HttpRequest) -> Any:
        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated:
            raise ForbiddenPrincipal  # a signed-in user may never call a service command
        expected = settings.AI_SERVICE_TOKEN
        header = request.headers.get("Authorization", "")
        scheme, _, presented = header.partition(" ")
        if not expected or scheme != "Bearer" or not presented:
            return None
        if not hmac.compare_digest(presented.encode(), expected.encode()):
            return None
        # Set when the service acts for one user (chat); the command checks that user's rights.
        on_behalf_of = request.headers.get("X-On-Behalf-Of", "").strip()[:64] or None
        return Principal(kind=KIND_SERVICE, id=SERVICE_ID, on_behalf_of=on_behalf_of)


service_token = ServiceTokenAuth()
