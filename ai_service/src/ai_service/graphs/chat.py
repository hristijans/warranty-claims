"""The chat graph. Story 6.3 gives it transport state only: store the Technician's message and
show the engine's current Question. Reading answers out of messages arrives in Story 6.4.

Every run re-reads the claim from the views and is a no-op unless the claim is still gathering
evidence. The checkpoint keeps ids and messages; the Question is recomputed, never stored as state.
"""

from datetime import date
from decimal import Decimal
from typing import Any

from langchain_core.messages import AIMessage
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph

from ai_service.checkpoint import NODE_INTAKE, ChatState
from ai_service.views import ViewReader
from engine import FactType, NextQuestion, RuleSet, evaluate

GATHERING = "gathering_evidence"


def _engine_value(fact_type: FactType, stored: Any) -> Any:
    if fact_type is FactType.NUMBER:
        return Decimal(stored)
    if fact_type is FactType.MULTI_CHOICE:
        return frozenset(stored)
    return stored


async def current_question(
    reader: ViewReader, claim_id: int, inspection_id: int
) -> tuple[str, str, int] | None:
    """(question id, text, answer_seq) the engine asks next, or None when nothing is asked."""
    claim = await reader.claim(claim_id)
    inspection = await reader.inspection(inspection_id)
    stored = await reader.rule_set(claim_id)
    if claim is None or inspection is None or stored is None or claim["status"] != GATHERING:
        return None
    rule_set = RuleSet.model_validate(stored)
    facts = {f.id: f for f in rule_set.facts}
    answers = {
        a["fact_id"]: _engine_value(facts[a["fact_id"]].type, a["value"])
        for a in await reader.current_answers(inspection_id)
        if a["fact_id"] in facts
    }
    as_of = claim["as_of_date"]
    decision = evaluate(
        rule_set, answers, as_of if isinstance(as_of, date) else date.fromisoformat(str(as_of))
    )
    if not isinstance(decision, NextQuestion):
        return None
    question = next(q for q in rule_set.questions if q.id == decision.question_id)
    return question.id, question.text, int(inspection["answer_seq"])


def question_message_id(inspection_id: int, question_id: str, answer_seq: int) -> str:
    return f"q-{inspection_id}-{question_id}-{answer_seq}"


def build_chat_graph(saver: BaseCheckpointSaver[Any], reader: ViewReader) -> Any:
    async def ask(state: ChatState) -> dict[str, Any]:
        asked = await current_question(reader, state["claim_id"], state["inspection_id"])
        if asked is None:
            return {"node": NODE_INTAKE}
        question_id, text, seq = asked
        message_id = question_message_id(state["inspection_id"], question_id, seq)
        if any(getattr(m, "id", None) == message_id for m in state.get("messages", [])):
            return {"node": NODE_INTAKE}  # already on screen: never asked twice
        return {"node": NODE_INTAKE, "messages": [AIMessage(id=message_id, content=text)]}

    builder: Any = StateGraph(ChatState)
    builder.add_node("ask", ask)
    builder.add_edge(START, "ask")
    builder.add_edge("ask", END)
    return builder.compile(checkpointer=saver)
