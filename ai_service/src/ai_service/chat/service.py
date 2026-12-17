"""Chat sessions: authorisation, history, message intake and the SSE stream."""

import asyncio
import time
from collections.abc import AsyncGenerator
from typing import Any

from langchain_core.messages import BaseMessage, HumanMessage
from pydantic import BaseModel

from ai_service.checkpoint import thread_id
from ai_service.graphs.chat import GATHERING
from ai_service.views import ViewReader

from .events import AgentMessage, AuthExpired, ErrorEvent, Typing, agent_text, sse
from .hub import EventHub
from .messages import MAX_CHARS, clean
from .token import TokenClaims

HEARTBEAT_SECONDS = 15.0


class Refused(Exception):  # noqa: N818 - a result, not a fault
    def __init__(self, status: int, event: ErrorEvent) -> None:
        self.status, self.event = status, event


def _event_for(message: BaseMessage, index: int) -> tuple[BaseModel, int]:
    text = str(message.content)
    message_id = str(getattr(message, "id", None) or f"m{index}")
    if isinstance(message, HumanMessage):
        return AgentMessage(message_id=message_id, role="technician", text=text), index + 1
    return agent_text(message_id, text), index + 1


class ChatService:
    def __init__(self, graph: Any, reader: ViewReader, hub: EventHub) -> None:
        self.graph, self.reader, self.hub = graph, reader, hub

    async def _check_live(self, claims: TokenClaims) -> None:
        """The token proves who; the database still decides whether chat is open."""
        claim = await self.reader.claim(claims.claim_id)
        inspection = await self.reader.inspection(claims.inspection_id)
        if (
            claim is None
            or inspection is None
            or inspection["claim_id"] != claims.claim_id
            or inspection["mode"] != "chat"
            or claim["status"] != GATHERING
        ):
            raise Refused(409, ErrorEvent(code="closed", message="This chat is closed."))

    def _config(self, claims: TokenClaims) -> dict[str, Any]:
        return {"configurable": {"thread_id": thread_id(claims.claim_id, claims.inspection_id)}}

    async def _run(self, claims: TokenClaims, messages: list[BaseMessage]) -> list[BaseMessage]:
        await self.graph.ainvoke(
            {
                "claim_id": claims.claim_id,
                "inspection_id": claims.inspection_id,
                "messages": messages,
            },
            self._config(claims),
        )
        state = await self.graph.aget_state(self._config(claims))
        return list(state.values.get("messages", []))

    async def post_message(self, claims: TokenClaims, message_id: str, text: str) -> bool:
        """Store the Technician's message and run the graph; False when it was already stored."""
        body = clean(text)
        if not body:
            raise Refused(422, ErrorEvent(code="empty", message="Write a message first."))
        if len(body) > MAX_CHARS:
            raise Refused(
                422,
                ErrorEvent(code="too_long", message=f"Keep a message to {MAX_CHARS} characters."),
            )
        if not 0 < len(message_id) <= 64:
            raise Refused(422, ErrorEvent(code="invalid", message="Message id is not valid."))
        await self._check_live(claims)
        async with self.hub.lock(claims.inspection_id):
            await self._run(claims, [])  # the Question is always on screen first
            before = await self._messages(claims)
            seen = {getattr(m, "id", None) for m in before}
            self.hub.publish(claims.inspection_id, Typing())
            after = await self._run(claims, [HumanMessage(id=message_id, content=body)])
            for index, message in enumerate(after):
                if getattr(message, "id", None) not in seen or index >= len(before):
                    event, event_id = _event_for(message, index)
                    self.hub.publish(claims.inspection_id, event, event_id)
        return message_id not in seen

    async def _messages(self, claims: TokenClaims) -> list[BaseMessage]:
        state = await self.graph.aget_state(self._config(claims))
        return list(state.values.get("messages", [])) if state and state.values else []

    async def stream(self, claims: TokenClaims, last_event_id: int = 0) -> AsyncGenerator[str]:
        await self._check_live(claims)
        queue = self.hub.subscribe(claims.inspection_id)  # before history: no event is missed
        sent = last_event_id
        try:
            async with self.hub.lock(claims.inspection_id):
                messages = await self._run(claims, [])  # shows the current Question first
            for index, message in enumerate(messages):
                event, event_id = _event_for(message, index)
                if event_id > sent:
                    sent = event_id
                    yield sse(event, event_id)
            while True:
                remaining = claims.expires_at - time.time()
                if remaining <= 0:
                    yield sse(AuthExpired())
                    return
                try:
                    item = await asyncio.wait_for(
                        queue.get(), timeout=min(HEARTBEAT_SECONDS, remaining)
                    )
                except TimeoutError:
                    yield ": ping\n\n"
                    continue
                if item.event_id is not None:
                    if item.event_id <= sent:
                        continue  # already delivered with the history
                    sent = item.event_id
                yield sse(item.event, item.event_id)
        finally:
            self.hub.unsubscribe(claims.inspection_id, queue)
