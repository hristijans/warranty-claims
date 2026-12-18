"""Which model serves which task. Provider, model and budget come from the environment only.

`AI_MODEL_<TASK>` is `provider:model` (providers: `fake`, `ollama`, `openai`) and
`AI_BUDGET_<TASK>_TOKENS` the monthly token budget. No code names a model.
"""

import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass

from langchain_core.embeddings import Embeddings
from langchain_core.language_models import BaseChatModel

from ai_service import config

from .errors import ModelConfigError
from .fake import FakeChatModel, FakeEmbeddings

TASKS = frozenset({"chat_intake", "policy_draft", "policy_embed"})


@dataclass(frozen=True)
class TaskConfig:
    task: str
    provider: str
    model: str
    monthly_token_budget: int


Factory = Callable[[TaskConfig], BaseChatModel]


def _fake(cfg: TaskConfig) -> BaseChatModel:
    return FakeChatModel()


def _ollama(cfg: TaskConfig) -> BaseChatModel:
    from langchain_ollama import ChatOllama

    return ChatOllama(model=cfg.model, base_url=config.ollama_base_url(), temperature=0)


def _openai(cfg: TaskConfig) -> BaseChatModel:
    from langchain_openai import ChatOpenAI

    # The API key is read from OPENAI_API_KEY by the client; it is never a parameter here.
    return ChatOpenAI(model=cfg.model, temperature=0)


EmbeddingFactory = Callable[[TaskConfig], Embeddings]


def _fake_embeddings(cfg: TaskConfig) -> Embeddings:
    return FakeEmbeddings()


def _ollama_embeddings(cfg: TaskConfig) -> Embeddings:
    from langchain_ollama import OllamaEmbeddings

    return OllamaEmbeddings(model=cfg.model, base_url=config.ollama_base_url())


def _openai_embeddings(cfg: TaskConfig) -> Embeddings:
    from langchain_openai import OpenAIEmbeddings

    return OpenAIEmbeddings(model=cfg.model)


_EMBEDDING_FACTORIES: dict[str, EmbeddingFactory] = {
    "fake": _fake_embeddings,
    "ollama": _ollama_embeddings,
    "openai": _openai_embeddings,
}
_FACTORIES: dict[str, Factory] = {"fake": _fake, "ollama": _ollama, "openai": _openai}


class ModelRegistry:
    def __init__(
        self,
        env: Mapping[str, str] | None = None,
        factories: Mapping[str, Factory] | None = None,
        embedding_factories: Mapping[str, EmbeddingFactory] | None = None,
    ) -> None:
        self._env = os.environ if env is None else env
        self._factories = {**_FACTORIES, **(factories or {})}
        self._embedding_factories = {**_EMBEDDING_FACTORIES, **(embedding_factories or {})}

    def config(self, task: str) -> TaskConfig:
        if task not in TASKS:
            raise ModelConfigError(f"unknown task {task!r}")
        key = task.upper()
        raw = self._env.get(f"AI_MODEL_{key}", "")
        provider, _, model = raw.partition(":")
        if not provider or not model:
            raise ModelConfigError(f"AI_MODEL_{key} must be 'provider:model'")
        if provider not in self._factories:
            raise ModelConfigError(f"unknown provider {provider!r} for {task}")
        budget_raw = self._env.get(f"AI_BUDGET_{key}_TOKENS", "")
        if not budget_raw.isdigit() or int(budget_raw) <= 0:
            raise ModelConfigError(f"AI_BUDGET_{key}_TOKENS must be a positive integer")
        return TaskConfig(task, provider, model, int(budget_raw))

    def model(self, task: str) -> tuple[TaskConfig, BaseChatModel]:
        cfg = self.config(task)
        return cfg, self._factories[cfg.provider](cfg)

    def embeddings(self, task: str) -> tuple[TaskConfig, Embeddings]:
        cfg = self.config(task)
        if cfg.provider not in self._embedding_factories:
            raise ModelConfigError(f"provider {cfg.provider!r} has no embeddings for {task}")
        return cfg, self._embedding_factories[cfg.provider](cfg)
