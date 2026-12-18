"""The chat graph, service and routes on an in-memory checkpoint and fake views."""

import time
from typing import Any

import httpx
import pytest
from chat_helpers import SECRET, mint
from fastapi import FastAPI
from langgraph.checkpoint.memory import InMemorySaver

from ai_service.chat.events import ChatEvent  # noqa: F401
from ai_service.chat.hub import EventHub
from ai_service.chat.routes import router
from ai_service.chat.service import ChatService, Refused
from ai_service.chat.token import TokenClaims
from ai_service.graphs.chat import Deps, Extraction
from engine import (
    BooleanValue,
    Comparison,
    Fact,
    FactType,
    Outcome,
    Question,
    Rule,
    RuleSet,
    SourceClause,
)

CLAUSE = SourceClause(document_id="d", char_start=0, char_end=10)


def _rule_set(text: str = "Is the case swollen?") -> dict[str, Any]:
    swollen = Comparison(fact_id="swollen", op="eq", value=BooleanValue(value=True))
    return RuleSet(
        facts=(Fact(id="swollen", name="Swollen", type=FactType.BOOLEAN),),
        questions=(Question(id="q1", fact_id="swollen", text=text, order=1, source_clause=CLAUSE),),
        rules=(Rule(id="r1", condition=swollen, outcome=Outcome.REPLACE, source_clause=CLAUSE),),
    ).model_dump(mode="json")


class FakeReader:
    def __init__(self, text: str = "Is the case swollen?") -> None:
        self.status, self.mode = "gathering_evidence", "chat"
        self.answers: list[dict[str, Any]] = []
        self._rule_set = _rule_set(text)
        self.reads = 0

    async def claim(self, claim_pk: int) -> dict[str, Any] | None:
        return {"id": 7, "status": self.status, "as_of_date": "2026-12-01"}

    async def inspection(self, inspection_id: int) -> dict[str, Any] | None:
        return {"id": 9, "claim_id": 7, "mode": self.mode, "answer_seq": len(self.answers)}

    async def rule_set(self, claim_pk: int) -> dict[str, Any] | None:
        return self._rule_set

    async def current_answers(self, inspection_id: int) -> list[dict[str, Any]]:
        return self.answers

    async def evaluation(self, inspection_id: int) -> dict[str, Any] | None:
        return None


CLAIMS = TokenClaims(user_id=5, claim_id=7, inspection_id=9, expires_at=int(time.time()) + 600)


class NoModel:
    """These tests exercise transport only: a reply is never read as an answer here."""

    async def call(self, *args: Any, **kwargs: Any) -> Any:
        return Extraction(is_answer=False)


class NoProposer:
    async def propose_answer(self, **kwargs: Any) -> dict[str, Any]:
        raise AssertionError("transport tests never propose")


def _service(reader: FakeReader | None = None) -> tuple[ChatService, FakeReader]:
    reader = reader or FakeReader()
    deps = Deps(
        reader=reader,  # type: ignore[arg-type]
        gateway=NoModel(),  # type: ignore[arg-type]
        proposer=NoProposer(),
        emit=lambda *_: None,
    )
    return ChatService.create(InMemorySaver(), deps, EventHub()), reader


async def _take(service: ChatService, claims: TokenClaims, count: int, after: int = 0) -> list[str]:
    frames: list[str] = []
    stream = service.stream(claims, after)
    async for frame in stream:
        frames.append(frame)
        if len(frames) == count:
            break
    await stream.aclose()
    return frames


@pytest.mark.anyio
async def test_the_first_load_shows_the_current_question_with_no_empty_state() -> None:
    service, _ = _service()
    (frame,) = await _take(service, CLAIMS, 1)
    assert "event: agent_message" in frame and "Is the case swollen?" in frame and "id: 1" in frame


@pytest.mark.anyio
async def test_reconnecting_returns_the_same_history_without_a_second_question() -> None:
    service, _ = _service()
    first = await _take(service, CLAIMS, 1)
    await service.post_message(CLAIMS, "m-1", "yes it is")
    again = await _take(service, CLAIMS, 2)
    assert first[0] == again[0] or "Is the case swollen?" in again[0]
    assert sum("Is the case swollen?" in f for f in again) == 1
    assert "yes it is" in again[1] and '"role":"technician"' in again[1]
    # Last-Event-ID: nothing before it is sent again; waiting then ends with expiry
    short = TokenClaims(5, 7, 9, int(time.time()) + 1)
    frames: list[str] = []
    async for frame in service.stream(short, last_event_id=3):
        frames.append(frame)
    assert all("agent_message" not in f for f in frames) and "auth_expired" in frames[-1]


@pytest.mark.anyio
async def test_a_message_is_stored_once_and_a_resend_adds_nothing() -> None:
    service, _ = _service()
    assert await service.post_message(CLAIMS, "m-1", "  hello  ") is True
    assert await service.post_message(CLAIMS, "m-1", "hello") is False
    frames = await _take(service, CLAIMS, 2)
    assert len(frames) == 2 and "hello" in frames[1]
    state = await service.graph.aget_state(service._config(CLAIMS))
    assert [m.content for m in state.values["messages"]].count("hello") == 1


@pytest.mark.anyio
async def test_a_long_or_empty_message_is_refused_before_any_work() -> None:
    service, reader = _service()
    for text, code in (("x" * 1001, "too_long"), ("   ", "empty")):
        with pytest.raises(Refused) as excinfo:
            await service.post_message(CLAIMS, "m", text)
        assert (excinfo.value.status, excinfo.value.event.code) == (422, code)
    await service.post_message(CLAIMS, "ok", "x" * 1000)
    state = await service.graph.aget_state(service._config(CLAIMS))
    assert len(state.values["messages"]) == 3  # question, message, the re-ask


@pytest.mark.anyio
@pytest.mark.parametrize("change", ["status", "mode"])
async def test_a_closed_or_form_inspection_is_refused(change: str) -> None:
    service, reader = _service()
    setattr(reader, change, "decided" if change == "status" else "form")
    with pytest.raises(Refused) as excinfo:
        await service.post_message(CLAIMS, "m", "hi")
    assert excinfo.value.event.code == "closed"
    with pytest.raises(Refused):
        await _take(service, CLAIMS, 1)


@pytest.mark.anyio
async def test_an_expired_token_ends_the_stream_with_auth_expired() -> None:
    service, _ = _service()
    short = TokenClaims(5, 7, 9, int(time.time()) + 1)
    frames = [f async for f in service.stream(short)]
    assert "agent_message" in frames[0] and "event: auth_expired" in frames[-1]


@pytest.mark.anyio
async def test_a_question_that_would_state_an_outcome_is_withheld() -> None:
    service, _ = _service(FakeReader("Should we replace it?"))
    (frame,) = await _take(service, CLAIMS, 1)
    assert "event: error" in frame and "blocked" in frame and "replace" not in frame


@pytest.mark.anyio
async def test_live_events_reach_an_open_stream() -> None:
    service, _ = _service()
    stream = service.stream(CLAIMS)
    assert "agent_message" in await anext(stream)
    import asyncio

    pending = asyncio.ensure_future(anext(stream))
    await asyncio.sleep(0.05)
    await service.post_message(CLAIMS, "m-9", "hello")
    kinds = []
    for frame in [await pending, await anext(stream)]:
        kinds.append(frame.split("\n")[1] if frame.startswith("id") else frame.split("\n")[0])
    await stream.aclose()
    assert "event: typing" in kinds[0] + kinds[1] and any("agent_message" in k for k in kinds)


def _client(service: ChatService | None) -> httpx.AsyncClient:
    app = FastAPI()
    app.include_router(router)
    if service is not None:
        app.state.chat = service
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")


@pytest.fixture(autouse=True)
def _secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CHAT_TOKEN_SECRET", SECRET)


@pytest.mark.anyio
@pytest.mark.parametrize(
    "header",
    [None, "Bearer", "Bearer junk", f"Bearer {mint(iid=10)}", f"Bearer {mint(exp=1)}"],
)
async def test_the_routes_need_a_valid_token_for_that_inspection(header: str | None) -> None:
    service, reader = _service()
    async with _client(service) as client:
        headers = {"Authorization": header} if header else {}
        message = await client.post(
            "/chat/9/messages", json={"message_id": "m", "text": "hi"}, headers=headers
        )
        stream = await client.get("/chat/9/stream", headers=headers)
    assert message.status_code == 401 and stream.status_code == 401
    assert message.json()["type"] in ("error", "auth_expired")
    state = await service.graph.aget_state(service._config(CLAIMS))
    assert not state.values  # nothing was stored


@pytest.mark.anyio
async def test_a_valid_token_posts_a_message_and_a_long_one_is_422() -> None:
    service, _ = _service()
    auth = {"Authorization": f"Bearer {mint()}"}
    async with _client(service) as client:
        ok = await client.post(
            "/chat/9/messages", json={"message_id": "m1", "text": "hi"}, headers=auth
        )
        long = await client.post(
            "/chat/9/messages", json={"message_id": "m2", "text": "x" * 1001}, headers=auth
        )
    assert ok.status_code == 202 and ok.json() == {"message_id": "m1", "duplicate": False}
    assert long.status_code == 422 and long.json()["code"] == "too_long"


@pytest.mark.anyio
async def test_without_a_database_the_chat_is_unavailable() -> None:
    async with _client(None) as client:
        response = await client.post(
            "/chat/9/messages",
            json={"message_id": "m", "text": "hi"},
            headers={"Authorization": f"Bearer {mint()}"},
        )
    assert response.status_code == 503 and response.json()["code"] == "unavailable"


def test_the_status_route_needs_no_token_and_says_only_whether_chat_is_available() -> None:
    from fastapi.testclient import TestClient

    from ai_service.main import app

    saved = getattr(app.state, "chat", None)
    app.state.chat = None
    try:
        response = TestClient(app).get("/chat/status")
    finally:
        app.state.chat = saved
    assert response.status_code == 200 and response.json() == {"available": False}
