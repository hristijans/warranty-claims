import pytest
from django.core.management import call_command
from django.test import Client, override_settings
from django.urls import path
from ninja import NinjaAPI

from accounts.errors import register_error_handlers
from accounts.models import ROLE_ADMIN, ROLE_BUILDER, ROLE_TECHNICIAN, Role, User
from accounts.permissions import require_role
from config.urls import urlpatterns as _base_urlpatterns

pytestmark = pytest.mark.django_db

PASSWORD = "correct-horse-battery"

# Sample endpoints for the role matrix, served from a test-only urlconf.
_sample = NinjaAPI(urls_namespace="sample", docs_url=None, openapi_url=None)
register_error_handlers(_sample)


@_sample.get("/admin-only", auth=require_role(ROLE_ADMIN))
def admin_only(request):  # type: ignore[no-untyped-def]
    return {"ok": True}


@_sample.get("/technician-only", auth=require_role(ROLE_TECHNICIAN))
def technician_only(request):  # type: ignore[no-untyped-def]
    return {"ok": True}


urlpatterns = [path("sample/", _sample.urls), *_base_urlpatterns]


def _user(role: str = ROLE_TECHNICIAN, **kwargs: object) -> User:
    user: User = User.objects.create_user(
        username=f"u-{role}", password=PASSWORD, role=role, **kwargs
    )
    return user


def _csrf_client() -> tuple[Client, str]:
    client = Client(enforce_csrf_checks=True)
    response = client.get("/api/auth/csrf")
    assert response.status_code == 204
    return client, response.cookies["csrftoken"].value


def _login(client: Client, token: str, username: str, password: str = PASSWORD):  # type: ignore[no-untyped-def]
    return client.post(
        "/api/auth/login",
        {"username": username, "password": password},
        content_type="application/json",
        headers={"X-CSRFToken": token},
    )


def test_roles_are_exactly_four() -> None:
    assert {label for _, label in Role.choices} == {
        "Technician",
        "Admin",
        "Builder",
        "Store Manager",
    }


def test_csrf_cookie_readable_by_js() -> None:
    response = Client().get("/api/auth/csrf")
    assert response.cookies["csrftoken"]["httponly"] == ""


def test_login_ok_sets_httponly_session() -> None:
    user = _user()
    client, token = _csrf_client()
    response = _login(client, token, user.username)
    assert response.status_code == 200
    assert response.json() == {"username": user.username, "role": "technician"}
    assert response.cookies["sessionid"]["httponly"] is True


def test_login_without_csrf_is_403() -> None:
    user = _user()
    response = Client(enforce_csrf_checks=True).post(
        "/api/auth/login",
        {"username": user.username, "password": PASSWORD},
        content_type="application/json",
    )
    assert response.status_code == 403


def test_logout_without_csrf_is_403() -> None:
    assert Client(enforce_csrf_checks=True).post("/api/auth/logout").status_code == 403


def test_failed_logins_are_identical() -> None:
    user = _user()
    inactive = _user(ROLE_BUILDER, is_active=False)
    bodies = set()
    for username, password in [
        ("nobody", PASSWORD),
        (user.username, "wrong"),
        (inactive.username, PASSWORD),
    ]:
        client, token = _csrf_client()
        response = _login(client, token, username, password)
        assert response.status_code == 401
        assert "sessionid" not in response.cookies
        bodies.add(response.content)
    assert len(bodies) == 1


def test_me_without_session_is_401() -> None:
    assert Client().get("/api/auth/me").status_code == 401


@pytest.mark.parametrize("role", Role.values)
def test_me_returns_role(role: str) -> None:
    user = _user(role)
    client = Client()
    client.force_login(user)
    response = client.get("/api/auth/me")
    assert response.status_code == 200
    assert response.json() == {"username": user.username, "role": role}


@pytest.mark.parametrize(
    ("username", "password"),
    [("bad\x00name", PASSWORD), ("u", "bad\x00pw"), ("x" * 151, PASSWORD), ("u", "p" * 1025)],
)
def test_login_rejects_malformed_input_without_session(username: str, password: str) -> None:
    client, token = _csrf_client()
    response = _login(client, token, username, password)
    assert 400 <= response.status_code < 500
    assert "sessionid" not in response.cookies


@pytest.mark.parametrize("roles", [(), ("admn",), (ROLE_ADMIN, "nope")])
def test_require_role_rejects_empty_or_unknown_roles(roles: tuple[str, ...]) -> None:
    with pytest.raises(ValueError, match="known roles"):
        require_role(*roles)


def test_logout_destroys_session() -> None:
    user = _user()
    client, token = _csrf_client()
    _login(client, token, user.username)
    old_cookie = client.cookies["sessionid"].value
    token = client.cookies["csrftoken"].value
    assert client.post("/api/auth/logout", headers={"X-CSRFToken": token}).status_code == 204
    replay = Client()
    replay.cookies["sessionid"] = old_cookie
    assert replay.get("/api/auth/me").status_code == 401


@override_settings(ROOT_URLCONF=__name__)
@pytest.mark.parametrize("role", Role.values)
@pytest.mark.parametrize(
    ("url", "allowed"),
    [("/sample/admin-only", ROLE_ADMIN), ("/sample/technician-only", ROLE_TECHNICIAN)],
)
def test_role_matrix(role: str, url: str, allowed: str) -> None:
    client = Client()
    assert client.get(url).status_code == 401
    client.force_login(_user(role))
    response = client.get(url)
    if role == allowed:
        assert response.status_code == 200
    else:
        assert response.status_code == 403
        assert response.json()["error"] == "ForbiddenPrincipal"


SEED_ENV = {
    "SEED_ADMIN_USERNAME": "admin",
    "SEED_ADMIN_PASSWORD": "admin-pw-1",
    "SEED_TECHNICIAN_USERNAME": "tech",
    "SEED_TECHNICIAN_PASSWORD": "tech-pw-1",
}


def _set_env(monkeypatch: pytest.MonkeyPatch, env: dict[str, str]) -> None:
    for key in (
        "SEED_ADMIN_USERNAME", "SEED_ADMIN_PASSWORD", "SEED_TECHNICIAN_USERNAME",
        "SEED_TECHNICIAN_PASSWORD", "SEED_BUILDER_USERNAME", "SEED_BUILDER_PASSWORD",
    ):  # fmt: skip
        monkeypatch.delenv(key, raising=False)
    for key, value in env.items():
        monkeypatch.setenv(key, value)


def test_seed_creates_and_rerun_changes_nothing(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from catalog.models import Category

    _set_env(
        monkeypatch, {**SEED_ENV, "SEED_BUILDER_USERNAME": "b", "SEED_BUILDER_PASSWORD": "b-pw"}
    )
    call_command("seed_initial_data")
    out = capsys.readouterr().out
    assert "admin-pw-1" not in out and "tech-pw-1" not in out and "b-pw" not in out
    assert dict(User.objects.values_list("username", "role")) == {
        "admin": "admin", "tech": "technician", "b": "builder",
    }  # fmt: skip
    assert list(Category.objects.values_list("name", flat=True)) == ["Battery"]
    assert User.objects.get(username="admin").check_password("admin-pw-1")

    _set_env(
        monkeypatch,
        {**SEED_ENV, "SEED_ADMIN_PASSWORD": "different", "SEED_BUILDER_USERNAME": "b",
         "SEED_BUILDER_PASSWORD": "other"},
    )  # fmt: skip
    call_command("seed_initial_data")
    assert User.objects.count() == 3
    assert Category.objects.count() == 1
    assert User.objects.get(username="admin").check_password("admin-pw-1")


def test_seed_without_builder(monkeypatch: pytest.MonkeyPatch) -> None:
    _set_env(monkeypatch, SEED_ENV)
    call_command("seed_initial_data")
    assert User.objects.count() == 2


@pytest.mark.parametrize("missing", list(SEED_ENV))
@pytest.mark.parametrize("empty", [True, False])
def test_seed_missing_variable_aborts_creating_nothing(
    monkeypatch: pytest.MonkeyPatch, missing: str, empty: bool
) -> None:
    from django.core.management.base import CommandError

    from catalog.models import Category

    env = {**SEED_ENV}
    if empty:
        env[missing] = ""
    else:
        del env[missing]
    _set_env(monkeypatch, env)
    with pytest.raises(CommandError, match=missing):
        call_command("seed_initial_data")
    assert User.objects.count() == 0
    assert Category.objects.count() == 0


def test_seed_builder_half_configured_aborts(monkeypatch: pytest.MonkeyPatch) -> None:
    from django.core.management.base import CommandError

    _set_env(monkeypatch, {**SEED_ENV, "SEED_BUILDER_USERNAME": "b"})
    with pytest.raises(CommandError, match="SEED_BUILDER_PASSWORD"):
        call_command("seed_initial_data")
    assert User.objects.count() == 0


def test_seed_duplicate_usernames_abort(monkeypatch: pytest.MonkeyPatch) -> None:
    from django.core.management.base import CommandError

    _set_env(monkeypatch, {**SEED_ENV, "SEED_TECHNICIAN_USERNAME": "admin"})
    with pytest.raises(CommandError, match="distinct"):
        call_command("seed_initial_data")
    assert User.objects.count() == 0


def test_seed_warns_on_existing_role_mismatch_and_inactive(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    User.objects.create_user(username="admin", password="x", role=ROLE_BUILDER, is_active=False)
    _set_env(monkeypatch, SEED_ENV)
    call_command("seed_initial_data")
    err = capsys.readouterr().err
    assert "stored role builder" in err
    assert "inactive" in err
    admin = User.objects.get(username="admin")
    assert admin.role == ROLE_BUILDER and not admin.is_active
