from fastapi.testclient import TestClient

from ai_service import health
from ai_service.celery_app import app as celery_app
from ai_service.config import CELERY_APP_NAME, QUEUE, TASK_PREFIX
from ai_service.main import app

client = TestClient(app)


def test_live_touches_nothing() -> None:
    health.CHECKS["broker"] = lambda: (_ for _ in ()).throw(AssertionError("touched"))
    try:
        response = client.get("/health/live")
    finally:
        health.CHECKS["broker"] = health.check_broker
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_ready_ok_and_failing() -> None:
    health.CHECKS["broker"] = lambda: True
    try:
        assert client.get("/health/ready").json() == {"status": "ok"}
        health.CHECKS["broker"] = lambda: False
        bad = client.get("/health/ready")
    finally:
        health.CHECKS["broker"] = health.check_broker
    assert bad.status_code == 503
    assert bad.json() == {"status": "unavailable", "failing": ["broker"]}


def test_ready_reports_unreachable_broker() -> None:
    # memory:// transport in tests is reachable; point at a closed port to prove the 503 path.
    celery_app.conf.broker_url = "redis://127.0.0.1:1/0"
    try:
        response = client.get("/health/ready")
    finally:
        celery_app.conf.broker_url = "memory://"  # the value pytest-env sets
    assert response.status_code == 503
    assert response.json()["failing"] == ["broker"]


def test_celery_app_identity() -> None:
    assert celery_app.main == CELERY_APP_NAME == "ai"
    assert celery_app.conf.task_default_queue == QUEUE == "ai"
    assert celery_app.conf.task_acks_late is True
    assert TASK_PREFIX == "ai."
