"""The `propose_answer` tool's call into Django. It can store a Proposal and nothing else."""

import uuid
from typing import Any

import httpx

from ai_service import config


class ProposalClient:
    def __init__(self, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._http = httpx.AsyncClient(
            base_url=config.backend_url(),
            headers={"Authorization": f"Bearer {config.service_token()}"},
            timeout=httpx.Timeout(10.0),
            transport=transport,
        )

    async def aclose(self) -> None:
        await self._http.aclose()

    async def propose_answer(
        self,
        *,
        inspection_id: int,
        fact_id: str,
        raw_value: Any,
        expected_answer_seq: int,
        on_behalf_of: str,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        """The stored Proposal, or the closed error body (Validation, NotAskable, ...)."""
        response = await self._http.post(
            f"/api/internal/inspections/{inspection_id}/proposals",
            json={
                "fact_id": fact_id,
                "raw_value": raw_value,
                "expected_answer_seq": expected_answer_seq,
            },
            headers={
                "Idempotency-Key": idempotency_key or f"propose-{uuid.uuid4().hex}",
                "X-On-Behalf-Of": on_behalf_of,
            },
        )
        body: dict[str, Any] = response.json()
        return body
