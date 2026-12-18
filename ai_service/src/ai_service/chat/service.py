"""Chat sessions: authorisation, history, message intake and the SSE stream."""

import asyncio
import time
from collections.abc import AsyncGenerator
from typing import Any

from langchain_core.messages import BaseMessage, HumanMessage
from langgraph.types import Command
from pydantic import BaseModel

from ai_service.checkpoint import thread_id
from ai_service.graphs.chat import GATHERING, Deps, build_chat_graph

from .events import (
    DEGRADED_LINE,
    AgentMessage,
    AuthExpired,
    Degraded,
    ErrorEvent,
    RecommendationReady,
    Typing,
    agent_text,
    sse,
)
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
    def __init__(self, graph: Any, deps: Deps, hub: EventHub) -> None:
        self.graph, self.deps, self.reader, self.hub = graph, deps, deps.reader, hub

    @classmethod
    def create(cls, saver: Any, deps: Deps, hub: EventHub) -> "ChatService":
        """Wire the graph so its events go to the open streams of that inspection."""
        deps.emit = hub.publish
        return cls(build_chat_graph(saver, deps), deps, hub)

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
        return {
            "configurable": {
                "thread_id": thread_id(claims.claim_id, claims.inspection_id),
                "user_id": str(claims.user_id),
            }
        }

    async def _waiting(self, claims: TokenClaims) -> bool:
        """True while the graph sits at the confirmation interrupt."""
        state = await self.graph.aget_state(self._config(claims))
        return bool(state is not None and state.next)

    async def _confirmation_landed(self, claims: TokenClaims) -> bool:
        """Django's answer_seq has moved past the last Proposal: the Technician confirmed."""
        proposals = [
            str(getattr(m, "id", ""))
            for m in await self._messages(claims)
            if str(getattr(m, "id", "")).startswith(f"prop-{claims.inspection_id}-")
        ]
        inspection = await self.reader.inspection(claims.inspection_id)
        if not proposals or inspection is None:
            return False
        proposed_at = int(proposals[-1].rsplit("-", 2)[1])
        return int(inspection["answer_seq"]) > proposed_at

    async def _degraded(self, claims: TokenClaims) -> bool:
        state = await self.graph.aget_state(self._config(claims))
        return bool(state and state.values and state.values.get("degraded"))

    async def available(self) -> bool:
        """The chooser's lightweight status: the model answered last time and has budget left."""
        return self.deps.availability.up and await self.deps.gateway.has_budget("chat_intake")

    async def _run(
        self, claims: TokenClaims, messages: list[BaseMessage], retry: bool = False
    ) -> list[BaseMessage]:
        config = self._config(claims)
        if not messages and await self._waiting(claims):
            # Nothing new to read: stay at the interrupt unless a confirmation has landed.
            if await self._confirmation_landed(claims):
                await self.graph.ainvoke(Command(resume=True), config)
            return await self._messages(claims)
        await self.graph.ainvoke(
            {
                "claim_id": claims.claim_id,
                "inspection_id": claims.inspection_id,
                "messages": messages,
                **({"failed": ""} if retry else {}),
            },
            config,
        )
        return await self._messages(claims)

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
        if await self._degraded(claims):
            raise Refused(409, ErrorEvent(code="degraded", message=DEGRADED_LINE))
        async with self.hub.lock(claims.inspection_id):
            known = {getattr(m, "id", None) for m in await self._messages(claims)}
            if message_id in known:  # a resend: stored already, so only retry its reply
                self._publish_new(claims, await self._run(claims, [], retry=True), known)
                return False
            current = await self._run(claims, [])  # the Question is on screen first
            self._publish_new(claims, current, known)
            seen = {getattr(m, "id", None) for m in current}
            self.hub.publish(claims.inspection_id, Typing())
            after = await self._run(claims, [HumanMessage(id=message_id, content=body)])
            self._publish_new(claims, after, seen)
        return True

    def _publish_new(
        self, claims: TokenClaims, messages: list[BaseMessage], seen: set[Any]
    ) -> None:
        for index, message in enumerate(messages):
            if getattr(message, "id", None) not in seen:
                event, event_id = _event_for(message, index)
                self.hub.publish(claims.inspection_id, event, event_id)

    async def resume(self, claims: TokenClaims) -> None:
        """The browser says a confirmation committed. Django state, re-read, is the instruction."""
        await self._check_live(claims)
        async with self.hub.lock(claims.inspection_id):
            seen = {getattr(m, "id", None) for m in await self._messages(claims)}
            if await self._waiting(claims):  # the interrupt ends; sync re-reads Django state
                await self.graph.ainvoke(Command(resume=True), self._config(claims))
                after = await self._messages(claims)
            else:
                after = await self._run(claims, [])
            self._publish_new(claims, after, seen)

    async def reject(self, claims: TokenClaims) -> None:
        """The Technician discarded the proposal in Django: ask the same Question again."""
        await self._check_live(claims)
        async with self.hub.lock(claims.inspection_id):
            seen = {getattr(m, "id", None) for m in await self._messages(claims)}
            if not await self._waiting(claims):
                return  # nothing pending here: a late or repeated call changes nothing
            await self.graph.ainvoke(Command(resume="rejected"), self._config(claims))
            self._publish_new(claims, await self._messages(claims), seen)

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
            if await self._degraded(claims):
                yield sse(Degraded())
            if any(str(getattr(m, "id", "")).startswith("done-") for m in messages):
                evaluation = await self.reader.evaluation(claims.inspection_id)
                if evaluation is not None:
                    yield sse(
                        RecommendationReady(
                            recommendation_id=str(evaluation["id"]),
                            inspection_id=str(claims.inspection_id),
                            answer_seq=int(evaluation["answer_seq"]),
                        )
                    )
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
