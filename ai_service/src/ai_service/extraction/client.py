"""Calls to the backend command API with the service token."""

import uuid
from typing import Any

import httpx

from ai_service.config import backend_url, service_token


class BackendClient:
    def __init__(self, transport: httpx.BaseTransport | None = None) -> None:
        self._http = httpx.Client(
            base_url=backend_url(),
            headers={"Authorization": f"Bearer {service_token()}"},
            timeout=httpx.Timeout(30.0),
            transport=transport,
        )

    def close(self) -> None:
        self._http.close()

    def download(self, attempt_id: int) -> bytes:
        issued = self._http.post(
            f"/api/internal/policy-attempts/{attempt_id}/download-url",
            headers={"Idempotency-Key": f"download-{attempt_id}-{uuid.uuid4().hex}"},
        )
        issued.raise_for_status()
        path = issued.json()["result"]["path"]
        file = self._http.get(path)
        file.raise_for_status()
        return file.content

    def report(self, upload_id: int, attempt_id: int, body: dict[str, Any]) -> None:
        response = self._http.post(
            "/api/internal/extraction-results",
            json={"upload_id": upload_id, "attempt_id": attempt_id, **body},
        )
        response.raise_for_status()
