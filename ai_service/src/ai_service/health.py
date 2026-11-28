"""Health checks. Responses never carry versions, configuration or user data."""

from collections.abc import Callable

from fastapi import APIRouter, Response
from pydantic import BaseModel

router = APIRouter()


class Live(BaseModel):
    status: str


class NotReady(BaseModel):
    status: str
    failing: list[str]


def check_broker() -> bool:
    from ai_service.celery_app import app

    try:
        with app.connection_for_read() as connection:
            connection.ensure_connection(max_retries=1, timeout=2)
    except Exception:  # noqa: BLE001 - never leak exception details
        return False
    return True


CHECKS: dict[str, Callable[[], bool]] = {"broker": check_broker}


@router.get("/health/live")
def live() -> Live:
    return Live(status="ok")


@router.get("/health/ready", response_model=Live | NotReady)
def ready(response: Response) -> Live | NotReady:
    failing = [name for name, check in CHECKS.items() if not check()]
    if failing:
        response.status_code = 503
        return NotReady(status="unavailable", failing=failing)
    return Live(status="ok")
