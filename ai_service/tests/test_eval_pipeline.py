"""`eval run pipeline`: the explicit command that drafts into an eval copy (Story 10.3)."""

from typing import Any

import pytest
from test_drafting import CLAUSES, ENV, FakeBackend, Sink, step

from ai_service.evals.pipeline import PipelineError, check_model, describe_config, run_pipeline
from ai_service.models.fake import FakeChatModel
from ai_service.models.gateway import ModelGateway
from ai_service.models.registry import ModelRegistry


class Builder:
    def __init__(self) -> None:
        self.started: list[dict[str, Any]] = []
        self.completed: list[tuple[int, str]] = []

    async def start(self, body: dict[str, Any], key: str) -> dict[str, Any]:
        self.started.append(body)
        return {"eval_run_id": 7, "upload_id": 5, "run_id": "eval-7", "on_behalf_of": "3"}

    async def complete(self, eval_run_id: int, failure: str, key: str) -> dict[str, Any]:
        self.completed.append((eval_run_id, failure))
        return {"status": "failed" if failure else "succeeded", "failure_reason": failure}


def _setup(
    replies: list[str], env: dict[str, str] | None = None
) -> tuple[ModelGateway, ModelRegistry, Builder, FakeBackend]:
    model = FakeChatModel().script(replies)
    registry = ModelRegistry(env=env or ENV, factories={"fake": lambda cfg: model})
    return ModelGateway(registry, Sink(), max_retries=1), registry, Builder(), FakeBackend()


@pytest.mark.anyio
async def test_the_pipeline_drafts_then_asks_for_the_run_to_be_scored() -> None:
    script = [step("propose_guidance", clause_id=CLAUSES[0]["id"]), step("finish")]
    gateway, registry, builder, backend = _setup(script)
    result = await run_pipeline(builder, backend, gateway, registry, policy_id=1, mode="full")
    assert result == {"eval_run_id": 7, "status": "succeeded", "failure_reason": ""}
    assert builder.started[0]["policy_id"] == 1
    assert builder.started[0]["config"] == {
        "draft_task": "fake:scripted", "prompt_id": "policy_draft.v1", "mode": "full",
    }  # fmt: skip
    assert builder.completed == [(7, "")]
    assert backend.finished[0]["outcome"] == "success" and len(backend.items) == 1
    assert backend.items[0]["run_id"] == "eval-7"


@pytest.mark.anyio
async def test_rag_runs_record_the_embedding_task_in_the_configuration() -> None:
    gateway, registry, builder, backend = _setup([step("finish")])
    await run_pipeline(builder, backend, gateway, registry, policy_id=1, mode="rag")
    assert builder.started[0]["config"]["embed_task"] == "fake:embed"
    assert builder.started[0]["config"]["mode"] == "rag"


@pytest.mark.anyio
async def test_a_failed_draft_is_reported_as_failed_not_complete() -> None:
    bad = step("propose_rule", condition={}, outcome="reject", clause_id="999")
    gateway, registry, builder, backend = _setup([bad])
    result = await run_pipeline(builder, backend, gateway, registry, policy_id=1, mode="full")
    assert result["status"] == "failed" and "drafting failed" in builder.completed[0][1]


def test_a_real_model_needs_an_explicit_opt_in() -> None:
    env = {**ENV, "AI_MODEL_POLICY_DRAFT": "openai:gpt-test"}
    registry = ModelRegistry(env=env)
    with pytest.raises(PipelineError, match="--allow-real-model"):
        check_model(registry, "full", allow_real=False)
    assert describe_config(registry, "full")["draft_task"] == "openai:gpt-test"
    assert check_model(registry, "full", allow_real=True)["mode"] == "full"


def test_a_missing_configuration_says_drafting_is_not_set_up() -> None:
    registry = ModelRegistry(env={})
    with pytest.raises(PipelineError, match="Drafting is not configured"):
        check_model(registry, "full", allow_real=False)


@pytest.mark.real_model
@pytest.mark.anyio
async def test_real_model_pipeline_is_opt_in_only() -> None:  # pragma: no cover
    pytest.skip("run with --real-models against a configured provider")
