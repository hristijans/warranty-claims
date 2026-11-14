from unittest.mock import patch

import pytest
from django.core.exceptions import ImproperlyConfigured
from django.test import Client

from config.env import optional, require


def test_live_ok_without_db() -> None:
    with patch("health.api.connection") as conn:
        response = Client().get("/health/live")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    conn.cursor.assert_not_called()


def test_ready_db_up() -> None:
    with patch("health.api.connection") as conn:
        response = Client().get("/health/ready")
    assert response.status_code == 200
    cursor = conn.cursor.return_value.__enter__.return_value
    cursor.execute.assert_called_once_with("SELECT 1")


def test_ready_db_down_names_component_without_details() -> None:
    with patch("health.api.connection") as conn:
        conn.cursor.side_effect = RuntimeError("secret-host-detail")
        response = Client().get("/health/ready")
    assert response.status_code == 503
    assert response.json()["failing"] == ["database"]
    assert "secret-host-detail" not in response.content.decode()


def test_missing_env_var_names_variable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SOME_REQUIRED_VAR", raising=False)
    with pytest.raises(ImproperlyConfigured, match="SOME_REQUIRED_VAR"):
        require("SOME_REQUIRED_VAR")


def test_require_empty_string_names_variable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SOME_REQUIRED_VAR", "")
    with pytest.raises(ImproperlyConfigured, match="SOME_REQUIRED_VAR"):
        require("SOME_REQUIRED_VAR")


def test_optional_default_and_value(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SOME_OPT_VAR", raising=False)
    assert optional("SOME_OPT_VAR", "d") == "d"
    monkeypatch.setenv("SOME_OPT_VAR", "")
    assert optional("SOME_OPT_VAR", "d") == "d"
    monkeypatch.setenv("SOME_OPT_VAR", "v")
    assert optional("SOME_OPT_VAR", "d") == "v"
