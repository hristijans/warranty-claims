from django.contrib.auth import authenticate, login, logout
from django.http import HttpRequest, HttpResponse
from django.middleware.csrf import get_token
from ninja import Field, NinjaAPI, Router, Schema, Status
from ninja.utils import check_csrf

from .errors import register_error_handlers
from .models import User
from .permissions import authenticated

api = NinjaAPI(urls_namespace="api", docs_url=None, openapi_url=None)
register_error_handlers(api)
router = Router()


class LoginIn(Schema):
    username: str = Field(max_length=150, pattern=r"^[^\x00]*$")
    password: str = Field(max_length=1024, pattern=r"^[^\x00]*$")


class MeOut(Schema):
    username: str
    role: str


class DetailOut(Schema):
    detail: str


@router.get("/csrf", response={204: None})
def csrf(request: HttpRequest) -> HttpResponse:
    get_token(request)  # makes CsrfViewMiddleware set the cookie on this response
    return HttpResponse(status=204)


@router.post("/login", response={200: MeOut, 401: DetailOut})
def login_view(request: HttpRequest, payload: LoginIn) -> HttpResponse | Status[MeOut | DetailOut]:
    if (denied := check_csrf(request)) is not None:
        return denied
    user = authenticate(request, username=payload.username, password=payload.password)
    if not isinstance(user, User):  # unknown, wrong password and inactive look identical
        return Status(401, DetailOut(detail="Invalid credentials"))
    login(request, user)
    return Status(200, MeOut(username=user.username, role=user.role))


@router.post("/logout", response={204: None})
def logout_view(request: HttpRequest) -> HttpResponse:
    if (denied := check_csrf(request)) is not None:
        return denied
    logout(request)
    return HttpResponse(status=204)


@router.get("/me", response=MeOut, auth=authenticated)
def me(request: HttpRequest) -> MeOut:
    user = request.auth
    return MeOut(username=user.username, role=user.role)


api.add_router("/auth", router)
