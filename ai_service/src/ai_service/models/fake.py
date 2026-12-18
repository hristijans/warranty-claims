"""A scripted chat model for tests and CI: no network, no randomness."""

import hashlib
from collections import deque
from collections.abc import Iterable
from typing import Any

from langchain_core.callbacks import CallbackManagerForLLMRun
from langchain_core.embeddings import Embeddings
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from pydantic import Field, PrivateAttr


class FakeChatModel(BaseChatModel):
    """Replies with the queued texts in order; the last one repeats. Records what it was sent."""

    _replies: deque[str] = PrivateAttr(default_factory=deque)
    _last: str = PrivateAttr(default="{}")
    seen: list[list[BaseMessage]] = Field(default_factory=list)

    def script(self, replies: Iterable[str]) -> "FakeChatModel":
        self._replies = deque(replies)
        return self

    @property
    def _llm_type(self) -> str:
        return "fake"

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        self.seen.append(list(messages))
        if self._replies:
            self._last = self._replies.popleft()
        words = sum(len(str(m.content).split()) for m in messages)
        message = AIMessage(
            content=self._last,
            usage_metadata={
                "input_tokens": words,
                "output_tokens": len(self._last.split()),
                "total_tokens": words + len(self._last.split()),
            },
        )
        return ChatResult(generations=[ChatGeneration(message=message)])


class FakeEmbeddings(Embeddings):
    """Bag-of-words vectors from a stable hash: texts that share words are close. No network."""

    DIMENSIONS = 32

    def _vector(self, text: str) -> list[float]:
        vector = [0.0] * self.DIMENSIONS
        for word in text.lower().split():
            digest = hashlib.sha256(word.strip(".,;:!?()\"'").encode()).digest()
            vector[digest[0] % self.DIMENSIONS] += 1.0
        return vector

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._vector(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vector(text)
