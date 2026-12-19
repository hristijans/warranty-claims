"""ai.draft_policy: run the compile graph for one drafting run and report how it ended."""

import asyncio
import logging
from typing import Any

import httpx

from ai_service import config
from ai_service.celery_app import app
from ai_service.drafting.client import DraftClient
from ai_service.drafting.index import PgIndexStore
from ai_service.graphs import compile as compile_graph
from ai_service.models.audit import BackendAudit
from ai_service.models.gateway import ModelGateway
from ai_service.models.registry import ModelRegistry
from ai_service.views import open_pool

log = logging.getLogger(__name__)

FINISH_ATTEMPTS = 4
FINISH_DELAY = 1.0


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
    except Exception:
        log.exception("drafting run %s crashed", deps.run_id)
        body = {"outcome": "failed", "reason": "error", "mode": deps.mode, "prompt_id": prompt_id}
    await _finish(deps, body)
    return body


async def _finish(deps: compile_graph.Deps, body: dict[str, Any]) -> None:
    """Report the end of the run, retrying only this call. Re-running the whole draft would spend
    the model again and send different payloads under the same idempotency keys; the finish
    command is idempotent, and a run that still cannot be closed is closed by the stale-run
    command on the backend."""
    for attempt in range(FINISH_ATTEMPTS):
        try:
            await deps.client.finish(
                deps.upload_id, deps.run_id, body, on_behalf_of=deps.on_behalf_of
            )
            return
        except httpx.HTTPError:
            if attempt == FINISH_ATTEMPTS - 1:
                raise
            await asyncio.sleep(FINISH_DELAY * 2**attempt)


async def _main(upload_id: int, run_id: str, on_behalf_of: str) -> dict[str, Any]:
    audit = BackendAudit()
    client = DraftClient()
    mode = config.drafting_mode()
    pool = open_pool() if mode == "rag" and config.database_configured() else None
    try:
        if pool is not None:
            await pool.open()
        deps = compile_graph.Deps(
            client=client,
            gateway=ModelGateway(ModelRegistry(), audit),
            upload_id=upload_id,
            run_id=run_id,
            on_behalf_of=on_behalf_of,
            mode=mode,
            store=PgIndexStore(pool) if pool is not None else None,
        )
        return await execute(deps)
    finally:
        if pool is not None:
            await pool.close()
        await client.aclose()
        await audit.aclose()


@app.task(name="ai.draft_policy", acks_late=True)
def draft_policy(upload_id: int, run_id: str, on_behalf_of: str) -> None:
    try:
        asyncio.run(_main(upload_id, run_id, on_behalf_of))
    except httpx.HTTPError:
        # Never run the draft twice. `expire_stale_drafts` closes the run as failed.
        log.error("could not close drafting run %s", run_id)
