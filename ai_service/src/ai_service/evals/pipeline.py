"""`eval run pipeline`: draft a policy into an eval-scoped copy, then have Django score it.

    uv run python -m ai_service.evals.pipeline --policy 1 [--mode rag] [--allow-real-model]

The real model is never used by accident: any provider but `fake` needs `--allow-real-model`,
spend is bounded by the registry's monthly budget, and nothing here runs in the default tests.
"""

import argparse
import asyncio
import sys
import uuid
from typing import Any

import httpx

from ai_service import config
from ai_service.drafting.client import DraftClient
from ai_service.drafting.tasks import execute
from ai_service.graphs import compile as compile_graph
from ai_service.models.audit import BackendAudit
from ai_service.models.errors import ModelConfigError
from ai_service.models.gateway import ModelGateway
from ai_service.models.registry import ModelRegistry


class PipelineError(Exception):
    """A clear, user-facing reason the run could not start or end."""


class BuilderClient:
    def __init__(self, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._http = httpx.AsyncClient(
            base_url=config.backend_url(),
            headers={"Authorization": f"Bearer {config.eval_builder_token()}"},
            timeout=httpx.Timeout(60.0),
            transport=transport,
        )

    async def aclose(self) -> None:
        await self._http.aclose()

    async def _post(self, path: str, body: dict[str, Any], key: str) -> dict[str, Any]:
        response = await self._http.post(path, json=body, headers={"Idempotency-Key": key})
        envelope: dict[str, Any] = response.json()
        if not envelope.get("ok"):
            error = envelope.get("error", {})
            raise PipelineError(f"{error.get('code')}: {error.get('message')}")
        result: dict[str, Any] = envelope["result"]
        return result

    async def start(self, body: dict[str, Any], key: str) -> dict[str, Any]:
        return await self._post("/api/internal/evals/pipeline-runs", body, key)

    async def complete(self, eval_run_id: int, failure: str, key: str) -> dict[str, Any]:
        return await self._post(
            f"/api/internal/evals/pipeline-runs/{eval_run_id}/complete", {"failure": failure}, key
        )


def describe_config(registry: ModelRegistry, mode: str) -> dict[str, Any]:
    """The configuration a stored run must carry: model and provider per task, prompt, mode."""
    draft = registry.config("policy_draft")
    out: dict[str, Any] = {
        "draft_task": f"{draft.provider}:{draft.model}",
        "prompt_id": compile_graph.PROMPT_ID,
        "mode": mode,
    }
    if mode == "rag":
        embed = registry.config("policy_embed")
        out["embed_task"] = f"{embed.provider}:{embed.model}"
    return out


def check_model(registry: ModelRegistry, mode: str, allow_real: bool) -> dict[str, Any]:
    try:
        settings = describe_config(registry, mode)
    except ModelConfigError as exc:
        raise PipelineError(
            f"Drafting is not configured ({exc}). Set AI_MODEL_POLICY_DRAFT and its budget."
        ) from None
    providers = {v.split(":", 1)[0] for k, v in settings.items() if k.endswith("_task")}
    if providers - {"fake"} and not allow_real:
        raise PipelineError(
            "This would call a real model. Pass --allow-real-model to run it on purpose."
        )
    return settings


async def run_pipeline(
    builder: Any,
    draft_client: Any,
    gateway: ModelGateway,
    registry: ModelRegistry,
    *,
    policy_id: int,
    mode: str,
    allow_real: bool = False,
    source_upload_id: int | None = None,
    baseline_version_id: int | None = None,
    admin_id: int | None = None,
    store: Any = None,
) -> dict[str, Any]:
    settings = check_model(registry, mode, allow_real)
    token = uuid.uuid4().hex
    started = await builder.start(
        {
            "policy_id": policy_id,
            "config": settings,
            "source_upload_id": source_upload_id,
            "baseline_version_id": baseline_version_id,
            "admin_id": admin_id,
        },
        f"pipeline-start-{token}",
    )
    deps = compile_graph.Deps(
        client=draft_client,
        gateway=gateway,
        upload_id=started["upload_id"],
        run_id=started["run_id"],
        on_behalf_of=started["on_behalf_of"],
        mode=mode,
        store=store,
    )
    failure = ""
    try:
        outcome = await execute(deps)
        if outcome["outcome"] == "failed":
            failure = f"drafting failed: {outcome.get('reason')}"
    except httpx.HTTPError as exc:
        failure = f"could not reach the backend: {exc.__class__.__name__}"
    except Exception as exc:  # a run that fails midway is stored as failed, never as complete
        failure = f"pipeline error: {exc.__class__.__name__}"
    done = await builder.complete(started["eval_run_id"], failure, f"pipeline-done-{token}")
    return {"eval_run_id": started["eval_run_id"], **done}


async def _main(args: argparse.Namespace) -> int:
    registry = ModelRegistry()
    audit = BackendAudit()
    builder, draft = BuilderClient(), DraftClient()
    try:
        result = await run_pipeline(
            builder,
            draft,
            ModelGateway(registry, audit),
            registry,
            policy_id=args.policy,
            mode=args.mode or config.drafting_mode(),
            allow_real=args.allow_real_model,
            source_upload_id=args.source_upload,
            baseline_version_id=args.baseline_version,
            admin_id=args.admin,
        )
    except PipelineError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    finally:
        await builder.aclose()
        await draft.aclose()
        await audit.aclose()
    print(f"run {result['eval_run_id']}: {result['status']}")
    if result["failure_reason"]:
        print(f"failed: {result['failure_reason']}", file=sys.stderr)
    print(f"print it with: manage.py eval show {result['eval_run_id']}")
    return 0 if result["status"] == "succeeded" else 1


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="ai_service.evals.pipeline")
    p.add_argument("--policy", type=int, required=True)
    p.add_argument("--mode", choices=["full", "rag"])
    p.add_argument("--source-upload", type=int)
    p.add_argument("--baseline-version", type=int)
    p.add_argument("--admin", type=int)
    p.add_argument("--allow-real-model", action="store_true")
    return asyncio.run(_main(p.parse_args(argv)))


if __name__ == "__main__":
    raise SystemExit(main())
