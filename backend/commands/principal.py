from dataclasses import dataclass

from django.http import HttpRequest

from accounts.models import User

KIND_USER = "user"
KIND_SERVICE = "service"
KIND_BUILDER = "builder"


@dataclass(frozen=True)
class Principal:
    kind: str
    id: str
    on_behalf_of: str | None = None


def principal_from_request(request: HttpRequest) -> Principal:
    """The principal always comes from the session, never from the request body."""
    user = getattr(request, "auth", None)
    if isinstance(user, Principal) and user.kind in (KIND_SERVICE, KIND_BUILDER):
        return user
    if not isinstance(user, User):
        raise TypeError("command endpoints must be guarded by an auth callable")
    return Principal(kind=KIND_USER, id=str(user.pk))
