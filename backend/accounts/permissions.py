from typing import Any

from django.http import HttpRequest

from .errors import ForbiddenPrincipal
from .models import Role, User


class RequireRole:
    """Ninja auth callable: 401 when there is no session, 403 ForbiddenPrincipal on wrong role."""

    def __init__(self, *roles: str) -> None:
        unknown = [r for r in roles if r not in Role.values]
        if not roles or unknown:
            raise ValueError(f"require_role needs known roles, got {list(roles)!r}")
        self.roles = frozenset(roles)

    def __call__(self, request: HttpRequest) -> Any:
        user = request.user
        if not user.is_authenticated:
            return None  # ninja turns this into 401
        if not isinstance(user, User):
            return None
        if user.role not in self.roles:
            raise ForbiddenPrincipal
        return user


def require_role(*roles: str) -> RequireRole:
    return RequireRole(*roles)


# Any signed-in user, whatever the role.
authenticated = RequireRole(*Role.values)
