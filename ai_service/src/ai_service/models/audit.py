"""Where model calls are audited: Django, through the service-token internal endpoints."""

from typing import Any, Protocol

import httpx

from ai_service import config

from .errors import AuditUnavailable


class AuditSink(Protocol):
    async def record(self, key: str, body: dict[str, Any]) -> None: ...

    async def month_tokens(self, task: str) -> int: ...


class BackendAudit:
    def __init__(self, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._http = httpx.AsyncClient(
            base_url=config.backend_url(),
            headers={"Authorization": f"Bearer {config.service_token()}"},
            timeout=httpx.Timeout(10.0),
            transport=transport,
        )

    async def aclose(self) -> None:
        await self._http.aclose()

    async def record(self, key: str, body: dict[str, Any]) -> None:
        try:
            response = await self._http.post(
                "/api/internal/model-calls", json=body, headers={"Idempotency-Key": key}
            )
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise AuditUnavailable("model call could not be audited") from exc

    async def month_tokens(self, task: str) -> int:
        try:
            response = await self._http.get("/api/internal/model-usage", params={"task": task})
            response.raise_for_status()
            return int(response.json()["total_tokens"])
        except (httpx.HTTPError, KeyError, ValueError) as exc:
            raise AuditUnavailable("model usage could not be read") from exc
