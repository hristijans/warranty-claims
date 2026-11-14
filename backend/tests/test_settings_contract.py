import importlib
import sys
from collections.abc import Callable
from types import ModuleType

import pytest
from django.core.exceptions import ImproperlyConfigured

PROD_ENV = {"CSRF_TRUSTED_ORIGINS": "https://warranty.example.com"}


@pytest.fixture
def load(monkeypatch: pytest.MonkeyPatch) -> Callable[[str, dict[str, str]], ModuleType]:
    def _load(name: str, env: dict[str, str]) -> ModuleType:
        monkeypatch.delenv("DJANGO_INSECURE_COOKIES", raising=False)
        monkeypatch.delenv("CSRF_TRUSTED_ORIGINS", raising=False)
        for key, value in env.items():
            monkeypatch.setenv(key, value)
        for mod in ("config.settings.base", "config.settings.dev", "config.settings.prod"):
            sys.modules.pop(mod, None)
        return importlib.import_module(name)

    return _load


def test_prod_contract(load: Callable[[str, dict[str, str]], ModuleType]) -> None:
    s = load("config.settings.prod", PROD_ENV)
    assert s.SESSION_COOKIE_SAMESITE == "Lax" and s.CSRF_COOKIE_SAMESITE == "Lax"
    assert s.SESSION_COOKIE_SECURE is True and s.CSRF_COOKIE_SECURE is True
    assert s.SESSION_COOKIE_HTTPONLY is True and s.CSRF_COOKIE_HTTPONLY is False
    assert s.CSRF_TRUSTED_ORIGINS == ["https://warranty.example.com"]
    assert s.SECURE_PROXY_SSL_HEADER == ("HTTP_X_FORWARDED_PROTO", "https")
    assert s.DEBUG is False


@pytest.mark.parametrize("origins", ["http://x.example.com", "https://a.example.com,http://b"])
def test_prod_rejects_non_https_origins(
    load: Callable[[str, dict[str, str]], ModuleType], origins: str
) -> None:
    with pytest.raises(ImproperlyConfigured, match="https"):
        load("config.settings.prod", {"CSRF_TRUSTED_ORIGINS": origins})


def test_prod_requires_origins(load: Callable[[str, dict[str, str]], ModuleType]) -> None:
    with pytest.raises(ImproperlyConfigured, match="CSRF_TRUSTED_ORIGINS"):
        load("config.settings.prod", {})


def test_prod_rejects_insecure_cookie_switch(
    load: Callable[[str, dict[str, str]], ModuleType],
) -> None:
    with pytest.raises(ImproperlyConfigured, match="DJANGO_INSECURE_COOKIES"):
        load("config.settings.prod", {**PROD_ENV, "DJANGO_INSECURE_COOKIES": "1"})


def test_dev_secure_by_default_and_relaxed_only_by_switch(
    load: Callable[[str, dict[str, str]], ModuleType], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DJANGO_INSECURE_COOKIES", "0")
    s = load("config.settings.dev", {})
    assert s.SESSION_COOKIE_SECURE is True and s.CSRF_COOKIE_SECURE is True
    s = load("config.settings.dev", {"DJANGO_INSECURE_COOKIES": "1"})
    assert s.SESSION_COOKIE_SECURE is False and s.CSRF_COOKIE_SECURE is False
    assert s.SESSION_COOKIE_SAMESITE == "Lax" and s.SESSION_COOKIE_HTTPONLY is True


def test_session_length_comes_from_env(
    load: Callable[[str, dict[str, str]], ModuleType],
) -> None:
    assert (
        load("config.settings.dev", {"SESSION_COOKIE_AGE_SECONDS": "1234"}).SESSION_COOKIE_AGE
        == 1234
    )
    assert (
        load("config.settings.dev", {"SESSION_COOKIE_AGE_SECONDS": "4321"}).SESSION_COOKIE_AGE
        == 4321
    )
