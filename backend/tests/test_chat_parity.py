"""The chat graph on a real database: same Answers, same next Questions as the form (Story 6.4)."""

import asyncio
import time
from typing import Any

import psycopg
import pytest
from django.db import connection, connections
from django.test import Client

from ai_service.chat.events import RecommendationReady
from ai_service.chat.hub import EventHub
from ai_service.chat.service import ChatService
from ai_service.chat.token import TokenClaims
from ai_service.checkpoint import make_checkpointer
from ai_service.graphs.chat import DONE_LINE, Deps, Extraction
from ai_service.views import ViewReader, open_pool
from claims.models import Answer, Claim, ClaimStatus, Evaluation, Inspection, Proposal
from customers.models import Customer
from tests.test_ai_database_role import PASSWORD, ROLE, ai_conn  # noqa: F401
from tests.test_answers import _answer, _setup, _state
from tests.test_approve import ctx  # noqa: F401
from tests.test_claims import customer  # noqa: F401
from tests.test_clauses import _storage, admin  # noqa: F401
from tests.test_rules_authoring import Ctx

pytestmark = pytest.mark.django_db(transaction=True)
# ruff: noqa: F811

TOKEN = "Bearer test-service-token"


class Scripted:
    """A model that reads the scripted value for the Question being asked."""

    def __init__(self, values: dict[str, Any]) -> None:
        self.values, self.calls = values, 0

    async def call(
        self, task: str, prompt: Any, variables: dict[str, str], *args: Any, **kw: Any
    ) -> Extraction:
        self.calls += 1
        question = variables["question_text"]
        if "swollen" in question:
            return Extraction(is_answer=True, value=self.values["swollen"])
        return Extraction(is_answer=True, value=self.values["volts"])


class DjangoProposer:
    """`propose_answer` against the real Django endpoint, through the test client."""

    async def propose_answer(self, **kw: Any) -> dict[str, Any]:
        def call() -> dict[str, Any]:
            try:
                response = Client().post(
                    f"/api/internal/inspections/{kw['inspection_id']}/proposals",
                    {
                        "fact_id": kw["fact_id"],
                        "raw_value": kw["raw_value"],
                        "expected_answer_seq": kw["expected_answer_seq"],
                    },
                    content_type="application/json",
                    headers={
                        "Authorization": TOKEN,
                        "X-On-Behalf-Of": kw["on_behalf_of"],
                        "Idempotency-Key": kw["idempotency_key"],
                    },
                )
                body: dict[str, Any] = response.json()
                return body
            finally:
                connections.close_all()

        return await asyncio.to_thread(call)


def _latest_proposal(inspection_id: int) -> Proposal:
    try:
        found: Proposal = Proposal.objects.filter(inspection_id=inspection_id).latest("pk")
        return found
    finally:
        connections.close_all()


def _confirm(tech: Client, proposal_id: str, value: Any) -> Any:
    from claims.answering import value_hash

    try:
        return tech.post(
            f"/api/proposals/{proposal_id}/confirm",
            {"normalized_value_hash": value_hash(value)},
            content_type="application/json",
            headers={"Idempotency-Key": f"confirm-{proposal_id}"},
        )
    finally:
        connections.close_all()


def test_chat_and_form_ask_the_same_questions_and_end_in_the_same_place(
    ai_conn: psycopg.Connection[Any], monkeypatch: pytest.MonkeyPatch, ctx: Ctx, customer: Customer
) -> None:
    db = connection.settings_dict
    for name, value in {
        "POSTGRES_HOST": db["HOST"],
        "POSTGRES_PORT": str(db["PORT"]),
        "POSTGRES_DB": db["NAME"],
        "POSTGRES_AI_USER": ROLE,
        "POSTGRES_AI_PASSWORD": PASSWORD,
    }.items():
        monkeypatch.setenv(name, value)
    tech, form_id = _setup(ctx, customer)
    claim = Claim.objects.get()

    # The form: answer the scripted values and record the next Question after each.
    form_sequence = [_state(tech, form_id)["current"]["id"]]
    seq = 0
    for question, value in (("q1", False), ("q2", "12.5")):
        assert _answer(tech, form_id, question, value, seq, key=f"f{seq}").status_code == 200
        seq += 1
        current = _state(tech, form_id)["current"]
        form_sequence.append(current["id"] if current else None)

    # The chat: a second attempt, driven by the real graph, real views and real commands.
    chat = Inspection.objects.create(claim=claim, number=2, mode="chat")
    claims = TokenClaims(claim.owner_id, claim.pk, chat.pk, int(time.time()) + 600)
    script = Scripted({"swollen": False, "volts": "12.5"})
    events: list[Any] = []

    async def run() -> list[str]:
        pool = open_pool()
        await pool.open(wait=True)
        try:
            deps = Deps(ViewReader(pool), script, DjangoProposer(), lambda *_: None)  # type: ignore[arg-type]
            hub = EventHub()
            service = ChatService.create(make_checkpointer(pool), deps, hub)
            inbox = hub.subscribe(chat.pk)
            asked: list[str] = []
            await service.resume(claims)  # shows the first Question
            for index, value in enumerate((False, "12.5")):
                await service.post_message(claims, f"m{index}", "my answer")
                proposal = await asyncio.to_thread(_latest_proposal, chat.pk)
                response = await asyncio.to_thread(_confirm, tech, str(proposal.pk), value)
                assert response.status_code == 200, response.content
                await service.resume(claims)
            while not inbox.empty():
                events.append(inbox.get_nowait().event)
            messages = await service._messages(claims)
            asked = [str(m.id) for m in messages if str(getattr(m, "id", "")).startswith("q-")]
            asked.append(str(messages[-1].content))
            return asked
        finally:
            await pool.close()

    asked = asyncio.run(run())
    chat_sequence = [a.split("-")[2] for a in asked[:-1]] + [None]
    assert chat_sequence == form_sequence == ["q1", "q2", None]
    assert asked[-1] == DONE_LINE
    # Same Answers stored, and the claim is untouched by the graph
    values = {
        i: sorted((a.fact_id, a.value) for a in Answer.objects.filter(inspection_id=i))
        for i in (int(form_id), chat.pk)
    }
    assert values[int(form_id)] == values[chat.pk] == [("swollen", False), ("volts", "12.5")]
    assert Claim.objects.get().status == ClaimStatus.GATHERING_EVIDENCE
    ready = [e for e in events if isinstance(e, RecommendationReady)]
    current = Evaluation.objects.get(inspection=chat, superseded_at__isnull=True)
    assert [(r.recommendation_id, r.answer_seq) for r in ready] == [(str(current.pk), 2)]
    assert current.kind == "recommendation"
