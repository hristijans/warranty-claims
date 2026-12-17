"""Registry, prompts and the model gateway, all on fake models and a fake audit sink."""

from typing import Any

import pytest
from pydantic import BaseModel

from ai_service.models.audit import AuditSink
from ai_service.models.errors import (
    AuditUnavailable,
    BudgetExceeded,
    ModelCallFailed,
    ModelConfigError,
    ModelOutputInvalid,
)
from ai_service.models.fake import FakeChatModel
from ai_service.models.gateway import ModelGateway
from ai_service.models.registry import ModelRegistry, TaskConfig
from ai_service.prompts import PromptError, load_prompt

ENV = {"AI_MODEL_CHAT_INTAKE": "fake:scripted", "AI_BUDGET_CHAT_INTAKE_TOKENS": "1000"}
VARS = {"question_text": "Is the case swollen?", "unit": "none"}


class Reply(BaseModel):
    value: bool


class Sink:
    def __init__(self, used: int = 0, fail: bool = False) -> None:
        self.used, self.fail = used, fail
        self.events: list[tuple[str, dict[str, Any]]] = []

    async def record(self, key: str, body: dict[str, Any]) -> None:
        if self.fail:
            raise AuditUnavailable("down")
        self.events.append((key, body))

    async def month_tokens(self, task: str) -> int:
        return self.used


def _gateway(
    replies: list[str] | Exception, sink: AuditSink, env: dict[str, str] | None = None
) -> tuple[ModelGateway, FakeChatModel]:
    fake = FakeChatModel()
    if isinstance(replies, Exception):
        error = replies

        async def boom(*_: Any, **__: Any) -> Any:
            raise error

        object.__setattr__(fake, "ainvoke", boom)
    else:
        fake.script(replies)
    registry = ModelRegistry(env=env or ENV, factories={"fake": lambda cfg: fake})
    return ModelGateway(registry, sink, max_retries=2), fake


async def _call(gateway: ModelGateway) -> Reply:
    return await gateway.call(
        "chat_intake", load_prompt("chat_intake.v1"), VARS, "yes it is swollen", Reply
    )


def test_registry_reads_provider_model_and_budget_from_config() -> None:
    cfg = ModelRegistry(env=ENV).config("chat_intake")
    assert cfg == TaskConfig("chat_intake", "fake", "scripted", 1000)
    assert isinstance(ModelRegistry(env=ENV).model("chat_intake")[1], FakeChatModel)


@pytest.mark.parametrize(
    "env",
    [
        {},
        {"AI_MODEL_CHAT_INTAKE": "nonsense", "AI_BUDGET_CHAT_INTAKE_TOKENS": "5"},
        {"AI_MODEL_CHAT_INTAKE": "weird:x", "AI_BUDGET_CHAT_INTAKE_TOKENS": "5"},
        {"AI_MODEL_CHAT_INTAKE": "fake:x"},
        {"AI_MODEL_CHAT_INTAKE": "fake:x", "AI_BUDGET_CHAT_INTAKE_TOKENS": "0"},
    ],
)
def test_registry_refuses_missing_or_bad_config(env: dict[str, str]) -> None:
    with pytest.raises(ModelConfigError):
        ModelRegistry(env=env).config("chat_intake")


def test_registry_refuses_an_unknown_task() -> None:
    with pytest.raises(ModelConfigError):
        ModelRegistry(env=ENV).config("poetry")


def test_no_source_file_names_a_model() -> None:
    from pathlib import Path

    import ai_service

    names = ("gpt-", "llama3", "llama-", "claude-", "mistral", "gemma", "qwen")
    for path in Path(ai_service.__file__).parent.rglob("*.py"):
        text = path.read_text().lower()
        assert not [n for n in names if n in text], path


def test_a_prompt_is_a_versioned_file_with_an_id() -> None:
    prompt = load_prompt("chat_intake.v1")
    assert prompt.id == "chat_intake.v1"
    assert "Is the case swollen?" in prompt.render(**VARS)
    with pytest.raises(PromptError):
        prompt.render(question_text="x")  # missing a variable
    with pytest.raises(PromptError):
        load_prompt("chat_intake")  # no version
    with pytest.raises(PromptError):
        load_prompt("../secrets.v1")


@pytest.mark.anyio
async def test_valid_output_is_parsed_and_audited_once() -> None:
    sink = Sink()
    gateway, fake = _gateway(['{"value": true}'], sink)
    assert (await _call(gateway)).value is True
    assert len(sink.events) == 1
    key, body = sink.events[0]
    assert body["outcome"] == "ok" and body["prompt_id"] == "chat_intake.v1"
    assert body["task"] == "chat_intake" and len(body["input_hash"]) == 64
    assert key == f"model-call-{body['trace_id']}"
    # no prompt or reply text is audited
    assert "swollen" not in str(body) and "true" not in str(body["output_hash"])
    assert len(fake.seen) == 1


@pytest.mark.anyio
async def test_invalid_output_is_retried_then_succeeds_with_one_event() -> None:
    sink = Sink()
    gateway, fake = _gateway(["nope", '{"value": "maybe"}', '{"value": false}'], sink)
    assert (await _call(gateway)).value is False
    assert len(fake.seen) == 3 and len(sink.events) == 1
    assert sink.events[0][1]["outcome"] == "ok" and sink.events[0][1]["input_tokens"] > 0


@pytest.mark.anyio
async def test_retries_are_bounded_then_the_call_fails_hard() -> None:
    sink = Sink()
    gateway, fake = _gateway(["nope"], sink)
    with pytest.raises(ModelOutputInvalid):
        await _call(gateway)
    assert len(fake.seen) == 3  # 1 try + 2 retries
    assert [e[1]["outcome"] for e in sink.events] == ["invalid_output"]


@pytest.mark.anyio
async def test_budget_refuses_before_the_model_runs_and_audits_the_refusal() -> None:
    sink = Sink(used=999)
    gateway, fake = _gateway(['{"value": true}'], sink)
    with pytest.raises(BudgetExceeded):
        await _call(gateway)
    assert fake.seen == []
    assert [e[1]["outcome"] for e in sink.events] == ["budget_exceeded"]


@pytest.mark.anyio
async def test_provider_failure_is_audited_and_raised() -> None:
    sink = Sink()
    gateway, _ = _gateway(TimeoutError("down"), sink)
    with pytest.raises(ModelCallFailed):
        await _call(gateway)
    assert [e[1]["outcome"] for e in sink.events] == ["error"]


@pytest.mark.anyio
async def test_no_result_is_released_when_the_audit_is_unreachable() -> None:
    gateway, _ = _gateway(['{"value": true}'], Sink(fail=True))
    with pytest.raises(AuditUnavailable):
        await _call(gateway)


@pytest.mark.real_model
@pytest.mark.anyio
async def test_real_model_answers_in_the_schema() -> None:
    import os

    registry = ModelRegistry()
    gateway = ModelGateway(registry, Sink())
    assert os.environ.get("AI_MODEL_CHAT_INTAKE")
    assert isinstance(await _call(gateway), Reply)
