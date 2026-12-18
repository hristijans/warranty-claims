"""The one door to a model: budget, bounded retries, schema-validated output, one audit event."""

import hashlib
import json
import uuid
from collections.abc import Callable
from typing import Any, TypeVar

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from pydantic import BaseModel, ValidationError

from ai_service import config
from ai_service.prompts import Prompt

from .audit import AuditSink
from .errors import BudgetExceeded, ModelCallFailed, ModelOutputInvalid
from .registry import ModelRegistry

T = TypeVar("T", bound=BaseModel)


def _hash(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()


def _estimate(messages: list[BaseMessage]) -> int:
    return max(1, sum(len(str(m.content)) for m in messages) // 4)


class ModelGateway:
    def __init__(
        self, registry: ModelRegistry, audit: AuditSink, *, max_retries: int | None = None
    ) -> None:
        self._registry = registry
        self._audit = audit
        self._retries = config.max_output_retries() if max_retries is None else max_retries

    async def has_budget(self, task: str) -> bool:
        """False when the task's monthly budget is used up or the task is not configured."""
        try:
            cfg = self._registry.config(task)
            return await self._audit.month_tokens(task) < cfg.monthly_token_budget
        except Exception:  # noqa: BLE001 - a status check never raises
            return False

    async def call(
        self,
        task: str,
        prompt: Prompt,
        variables: dict[str, str],
        user_text: str,
        schema: type[T],
        reject: Callable[[str], bool] | None = None,
        subject: str = "",
    ) -> T:
        """Return validated output, or raise. The audit event is written before any result is."""
        cfg, model = self._registry.model(task)
        trace_id = uuid.uuid4().hex
        system = SystemMessage(content=prompt.render(**variables))
        messages: list[BaseMessage] = [system, HumanMessage(content=user_text)]
        base = {
            "task": task,
            "provider": cfg.provider,
            "model": cfg.model,
            "prompt_id": prompt.id,
            "input_hash": _hash([m.content for m in messages]),
            "trace_id": trace_id,
            "subject": subject,
        }
        key = f"model-call-{trace_id}"

        used = await self._audit.month_tokens(task)
        if used + _estimate(messages) > cfg.monthly_token_budget:
            await self._audit.record(
                key,
                {
                    **base,
                    "output_hash": "",
                    "input_tokens": 0,
                    "output_tokens": 0,
                    "outcome": "budget_exceeded",
                },
            )
            raise BudgetExceeded(f"monthly token budget for {task} is used up")

        tokens_in = tokens_out = 0
        output_hash = ""
        failure: Exception | None = None
        result: T | None = None
        outcome = "invalid_output"
        for _ in range(self._retries + 1):
            try:
                reply = await model.ainvoke(messages)
            except Exception as exc:  # provider outage or timeout; the cause is kept
                failure, outcome = exc, "error"
                break
            usage = reply.usage_metadata if isinstance(reply, AIMessage) else None
            tokens_in += usage["input_tokens"] if usage else _estimate(messages)
            tokens_out += usage["output_tokens"] if usage else len(str(reply.content)) // 4
            text = str(reply.content)
            output_hash = hashlib.sha256(text.encode()).hexdigest()
            if reject is not None and reject(text):
                continue  # counts as an invalid attempt and is retried within the bound
            try:
                result = schema.model_validate_json(text)
            except (ValidationError, ValueError):
                continue
            outcome = "ok"
            break

        await self._audit.record(
            key,
            {
                **base,
                "output_hash": output_hash,
                "input_tokens": tokens_in,
                "output_tokens": tokens_out,
                "outcome": outcome,
            },
        )
        if outcome == "error":
            raise ModelCallFailed("the model call failed") from failure
        if result is None:
            raise ModelOutputInvalid(f"no valid output after {self._retries + 1} attempts")
        return result

    async def embed(
        self, task: str, texts: list[str], *, subject: str = "", prompt_id: str = "embedding.v1"
    ) -> tuple[str, list[list[float]]]:
        """Vectors for `texts` and the embedding model id. Budgeted and audited like any call;
        the audit holds hashes and counts, never the text."""
        cfg, embedder = self._registry.embeddings(task)
        trace_id = uuid.uuid4().hex
        base = {
            "task": task,
            "provider": cfg.provider,
            "model": cfg.model,
            "prompt_id": prompt_id,
            "input_hash": _hash(texts),
            "trace_id": trace_id,
            "subject": subject,
        }
        key = f"model-call-{trace_id}"
        tokens = max(1, sum(len(t) for t in texts) // 4)
        if await self._audit.month_tokens(task) + tokens > cfg.monthly_token_budget:
            await self._audit.record(
                key,
                {**base, "output_hash": "", "input_tokens": 0, "output_tokens": 0,
                 "outcome": "budget_exceeded"},
            )  # fmt: skip
            raise BudgetExceeded(f"monthly token budget for {task} is used up")
        try:
            vectors = await embedder.aembed_documents(texts)
        except Exception as exc:
            await self._audit.record(
                key,
                {**base, "output_hash": "", "input_tokens": tokens, "output_tokens": 0,
                 "outcome": "error"},
            )  # fmt: skip
            raise ModelCallFailed("the embedding call failed") from exc
        await self._audit.record(
            key,
            {**base, "output_hash": _hash(vectors), "input_tokens": tokens, "output_tokens": 0,
             "outcome": "ok"},
        )  # fmt: skip
        return cfg.model, [list(map(float, v)) for v in vectors]
