"""The AI service against a real Postgres: views, checkpoints and prompt contents (Story 6.1).

These live with the backend tests because they need the migrated schema; they use the AI service
only through its public modules, as the running service does.
"""

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

import psycopg
import pytest
from django.db import connection
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel

from ai_service.checkpoint import ChatState, load_or_rebuild, make_checkpointer, thread_id
from ai_service.models.fake import FakeChatModel
from ai_service.models.gateway import ModelGateway
from ai_service.models.registry import ModelRegistry
from ai_service.prompts import load_prompt
from ai_service.views import ViewReader, open_pool
from claims.models import Claim, ClaimStatus, Inspection
from customers.models import Customer
from tests.test_ai_database_role import PASSWORD, ROLE, ai_conn  # noqa: F401
from tests.test_answers import _answer, _setup
from tests.test_approve import ctx  # noqa: F401
from tests.test_claims import customer  # noqa: F401
from tests.test_clauses import _storage, admin  # noqa: F401
from tests.test_rules_authoring import Ctx

pytestmark = pytest.mark.django_db(transaction=True)
# ruff: noqa: F811


@pytest.fixture
def ai_env(monkeypatch: pytest.MonkeyPatch, ai_conn: psycopg.Connection[Any]) -> None:  # noqa: F811
    db = connection.settings_dict
    monkeypatch.setenv("POSTGRES_HOST", db["HOST"])
    monkeypatch.setenv("POSTGRES_PORT", str(db["PORT"]))
    monkeypatch.setenv("POSTGRES_DB", db["NAME"])
    monkeypatch.setenv("POSTGRES_AI_USER", ROLE)
    monkeypatch.setenv("POSTGRES_AI_PASSWORD", PASSWORD)


def _run[T](work: Callable[[Any, ViewReader], Awaitable[T]]) -> T:
    async def go() -> T:
        pool = open_pool()
        await pool.open(wait=True)
        try:
            return await work(pool, ViewReader(pool))
        finally:
            await pool.close()

    return asyncio.run(go())


class Saved(ChatState):
    pass


class Wider(ChatState):
    outcome: str  # a key the checkpoint must never carry


def _graph(state: type, saver: Any) -> Any:
    def node(s: Any) -> dict[str, Any]:
        update: dict[str, Any] = {"node": "intake", "messages": [AIMessage(content="hello")]}
        if "outcome" in state.__annotations__:
            update["outcome"] = "replace"
        return update

    builder: Any = StateGraph(state)
    builder.add_node("intake", node)
    builder.add_edge(START, "intake")
    builder.add_edge("intake", END)
    return builder.compile(checkpointer=saver)


def _ids() -> tuple[int, int]:
    return Claim.objects.get().pk, Inspection.objects.get().pk


def test_a_checkpoint_saves_and_reloads_with_ids_and_messages_only(
    ai_env: None, ctx: Ctx, customer: Customer
) -> None:
    tech, _ = _setup(ctx, customer)
    claim_id, inspection_id = _ids()
    config = {"configurable": {"thread_id": thread_id(claim_id, inspection_id)}}

    async def work(pool: Any, reader: ViewReader) -> tuple[Any, ChatState | None]:
        graph = _graph(Saved, make_checkpointer(pool))
        await graph.ainvoke(
            {
                "claim_id": claim_id,
                "inspection_id": inspection_id,
                "node": "start",
                "messages": [HumanMessage(content="hi")],
            },
            config,
        )
        reloaded = await graph.aget_state(config)
        # a fresh saver on the same database sees it too
        again = await load_or_rebuild(make_checkpointer(pool), reader, claim_id, inspection_id)
        return reloaded.values, again

    values, again = _run(work)
    assert values["claim_id"] == claim_id and values["node"] == "intake"
    assert [m.content for m in values["messages"]] == ["hi", "hello"]
    assert again is not None and [m.content for m in again["messages"]] == ["hi", "hello"]
    with connection.cursor() as cursor:
        cursor.execute("SELECT DISTINCT channel FROM ai.checkpoint_blobs")
        channels = {row[0] for row in cursor.fetchall()}
    assert channels <= {"claim_id", "inspection_id", "node", "messages", "__start__"}


def test_a_missing_checkpoint_is_rebuilt_from_the_claim_status(
    ai_env: None, ctx: Ctx, customer: Customer
) -> None:
    _setup(ctx, customer)
    claim_id, inspection_id = _ids()

    def rebuild() -> ChatState | None:
        return _run(
            lambda pool, reader: load_or_rebuild(
                make_checkpointer(pool), reader, claim_id, inspection_id
            )
        )

    state = rebuild()
    assert state == {
        "claim_id": claim_id,
        "inspection_id": inspection_id,
        "node": "intake",
        "messages": [],
    }
    Claim.objects.filter(pk=claim_id).update(status=ClaimStatus.DECIDED)
    done = rebuild()
    assert done is not None and done["node"] == "done"
    # a claim or inspection the views do not show is not rebuilt at all
    Claim.objects.filter(pk=claim_id).update(deleted_at="2026-01-01T00:00:00Z")
    assert rebuild() is None


def test_a_checkpoint_with_unexpected_state_is_discarded_not_trusted(
    ai_env: None, ctx: Ctx, customer: Customer
) -> None:
    _setup(ctx, customer)
    claim_id, inspection_id = _ids()
    config = {"configurable": {"thread_id": thread_id(claim_id, inspection_id)}}

    async def work(pool: Any, reader: ViewReader) -> ChatState | None:
        await _graph(Wider, make_checkpointer(pool)).ainvoke(
            {"claim_id": claim_id, "inspection_id": inspection_id, "node": "x", "messages": []},
            config,
        )
        return await load_or_rebuild(make_checkpointer(pool), reader, claim_id, inspection_id)

    state = _run(work)
    assert state is not None and state["messages"] == [] and state["node"] == "intake"


def test_the_view_reader_returns_state_without_customer_data(
    ai_env: None, ctx: Ctx, customer: Customer
) -> None:
    tech, inspection = _setup(ctx, customer)
    _answer(tech, inspection, "q1", False, 0)
    claim_id, inspection_id = _ids()

    async def work(pool: Any, reader: ViewReader) -> tuple[Any, Any, Any, Any]:
        return (
            await reader.claim(claim_id),
            await reader.inspection(inspection_id),
            await reader.rule_set(claim_id),
            await reader.current_answers(inspection_id),
        )

    claim, insp, rule_set, answers = _run(work)
    assert claim["status"] == "gathering_evidence" and "customer_id" not in claim
    assert insp["mode"] == "form" and rule_set["questions"][0]["id"] == "q1"
    assert [(a["fact_id"], a["value"]) for a in answers] == [("swollen", False)]


class Reply(BaseModel):
    value: bool


def test_no_personal_data_of_a_fake_customer_reaches_a_prompt_payload(
    ai_env: None, ctx: Ctx, customer: Customer
) -> None:
    Customer.objects.filter(pk=customer.pk).update(
        name="Zorbo Quentin Marlowe",
        contact_person="Ilse Vandermeer",
        phone="+31 6 5550 9876",
        email="zorbo.marlowe@example.invalid",
        address="12 Quillfeather Lane, Nowhereville",
    )
    _setup(ctx, customer)
    claim_id, inspection_id = _ids()
    fake = FakeChatModel().script(['{"value": true}'])
    sent: list[dict[str, Any]] = []

    class Sink:
        async def record(self, key: str, body: dict[str, Any]) -> None:
            sent.append(body)

        async def month_tokens(self, task: str) -> int:
            return 0

    env = {"AI_MODEL_CHAT_INTAKE": "fake:x", "AI_BUDGET_CHAT_INTAKE_TOKENS": "100000"}
    gateway = ModelGateway(ModelRegistry(env=env, factories={"fake": lambda c: fake}), Sink())

    async def work(pool: Any, reader: ViewReader) -> None:
        rule_set = await reader.rule_set(claim_id)
        claim = await reader.claim(claim_id)
        assert rule_set is not None and claim is not None
        question = rule_set["questions"][0]["text"]
        await gateway.call(
            "chat_intake",
            load_prompt("chat_intake.v1"),
            {"question_text": question, "unit": "none"},
            f"serial {claim['serial_number']}: yes",
            Reply,
        )

    _run(work)
    payload = " ".join(str(m.content) for m in fake.seen[0])
    audit = " ".join(str(b) for b in sent)
    for value in (
        "Zorbo",
        "Marlowe",
        "Ilse",
        "Vandermeer",
        "5550 9876",
        "example.invalid",
        "Quillfeather",
    ):
        assert value not in payload and value not in audit
