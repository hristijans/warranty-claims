"""ai.draft_policy: run the compile graph for one drafting run and report how it ended."""

import asyncio
import logging
from typing import Any

import httpx

from ai_service import config
from ai_service.celery_app import app
from ai_service.drafting.client import DraftClient
from ai_service.graphs import compile as compile_graph
from ai_service.models.audit import BackendAudit
from ai_service.models.gateway import ModelGateway
from ai_service.models.registry import ModelRegistry

log = logging.getLogger(__name__)

MAX_RETRIES = 3


async def execute(
    deps: compile_graph.Deps, prompt_id: str = compile_graph.PROMPT_ID
) -> dict[str, Any]:
    """Run the graph and tell Django how it ended. Whatever happens, the run is closed: a failed
    run still lets the Policy reach Ready for review with what was written."""
    body: dict[str, Any]
    try:
        state = await compile_graph.run(deps)
        body = {
            "outcome": "success",
            "mode": deps.mode,
            "embedding_model": state.get("embedding_model", ""),
            "prompt_id": prompt_id,
        }
    except compile_graph.DraftFailed as exc:
        log.warning("drafting run %s failed: %s", deps.run_id, exc.reason)
        body = {
            "outcome": "failed",
            "reason": exc.reason,
            "mode": deps.mode,
            "prompt_id": prompt_id,
        }
    except httpx.HTTPError:
        raise
    except Exception:
        log.exception("drafting run %s crashed", deps.run_id)
        body = {"outcome": "failed", "reason": "error", "mode": deps.mode, "prompt_id": prompt_id}
    await deps.client.finish(deps.upload_id, deps.run_id, body, on_behalf_of=deps.on_behalf_of)
    return body


async def _main(upload_id: int, run_id: str, on_behalf_of: str) -> dict[str, Any]:
    audit = BackendAudit()
    client = DraftClient()
    try:
        deps = compile_graph.Deps(
            client=client,
            gateway=ModelGateway(ModelRegistry(), audit),
            upload_id=upload_id,
            run_id=run_id,
            on_behalf_of=on_behalf_of,
            mode=config.drafting_mode(),
        )
        return await execute(deps)
    finally:
        await client.aclose()
        await audit.aclose()


@app.task(name="ai.draft_policy", bind=True, max_retries=MAX_RETRIES, acks_late=True)
def draft_policy(self, upload_id: int, run_id: str, on_behalf_of: str) -> None:  # type: ignore[no-untyped-def]
    try:
        asyncio.run(_main(upload_id, run_id, on_behalf_of))
    except httpx.HTTPError as exc:
        # The backend could not be reached to report; finish is idempotent, so try again.
        if self.request.retries < MAX_RETRIES:
            raise self.retry(exc=exc, countdown=2 ** (self.request.retries + 1)) from exc
        log.error("could not close drafting run %s", run_id)
