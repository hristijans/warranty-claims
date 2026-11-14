from django.db import connection
from django.http import HttpRequest
from ninja import NinjaAPI, Schema, Status


class LiveOut(Schema):
    status: str


class ReadyOut(Schema):
    status: str


class NotReadyOut(Schema):
    status: str
    failing: list[str]


api = NinjaAPI(urls_namespace="health", docs_url=None, openapi_url=None)


@api.get("/health/live", response=LiveOut)
def live(request: HttpRequest) -> LiveOut:
    return LiveOut(status="ok")


@api.get("/health/ready", response={200: ReadyOut, 503: NotReadyOut})
def ready(request: HttpRequest) -> Status[ReadyOut | NotReadyOut]:
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
    except Exception:  # noqa: BLE001 - never leak exception details
        return Status(503, NotReadyOut(status="unavailable", failing=["database"]))
    return Status(200, ReadyOut(status="ok"))
