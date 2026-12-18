"""Calls to the backend's drafting commands with the service token, on behalf of an Admin."""

from typing import Any

import httpx

from ai_service import config


class DraftClient:
    def __init__(self, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._http = httpx.AsyncClient(
            base_url=config.backend_url(),
            headers={"Authorization": f"Bearer {config.service_token()}"},
            timeout=httpx.Timeout(30.0),
            transport=transport,
        )

    async def aclose(self) -> None:
        await self._http.aclose()

    def _root(self, upload_id: int) -> str:
        return f"/api/internal/policy-drafts/{upload_id}"

    async def context(self, upload_id: int, run_id: str, on_behalf_of: str) -> dict[str, Any]:
        """Clauses (text from storage) and the draft so far. Raises on a refused call."""
        response = await self._http.get(
            f"{self._root(upload_id)}/context",
            params={"run_id": run_id},
            headers={"X-On-Behalf-Of": on_behalf_of},
        )
        response.raise_for_status()
        result: dict[str, Any] = response.json()["result"]
        return result

    async def propose(
        self,
        upload_id: int,
        path: str,
        body: dict[str, Any],
        *,
        run_id: str,
        prompt_id: str,
        on_behalf_of: str,
        key: str,
    ) -> dict[str, Any]:
        """The command's envelope: `{ok: true, result}` or `{ok: false, error}`."""
        response = await self._http.post(
            f"{self._root(upload_id)}/{path}",
            json={**body, "run_id": run_id, "prompt_id": prompt_id},
            headers={"Idempotency-Key": key, "X-On-Behalf-Of": on_behalf_of},
        )
        envelope: dict[str, Any] = response.json()
        return envelope

    async def finish(
        self,
        upload_id: int,
        run_id: str,
        body: dict[str, Any],
        *,
        on_behalf_of: str,
    ) -> None:
        response = await self._http.post(
            f"{self._root(upload_id)}/runs/{run_id}/finish",
            json=body,
            headers={
                "Idempotency-Key": f"finish-{upload_id}-{run_id}",
                "X-On-Behalf-Of": on_behalf_of,
            },
        )
        response.raise_for_status()
