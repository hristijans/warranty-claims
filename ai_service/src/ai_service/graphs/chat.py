"""The chat intake graph (Story 6.4).

sync -> reply -> await_confirmation -> sync. Every sentence the assistant says is built by code;
the model only extracts a value from the Technician's reply, as schema-validated output. The
engine, not the graph, decides which Question comes next. The graph proposes through
`propose_answer` and never confirms, submits or decides. Every run starts by re-reading the claim
from the views (AD-16), and a node makes no command call before `interrupt()`.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any, Protocol

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt
from pydantic import BaseModel

from ai_service.chat.availability import Availability
from ai_service.chat.events import (
    FAILED_LINE,
    Degraded,
    ErrorEvent,
    ProposalCreated,
    RecommendationReady,
)
from ai_service.chat.messages import delimit
from ai_service.checkpoint import NODE_DONE, NODE_INTAKE, ChatState
from ai_service.models.errors import BudgetExceeded, ModelError
from ai_service.models.gateway import ModelGateway
from ai_service.prompts import load_prompt
from ai_service.views import ViewReader
from engine import FactType, NextQuestion, RuleSet, evaluate

GATHERING = "gathering_evidence"
PROMPT_ID = "chat_intake.v2"
MAX_ATTEMPTS = 3
MAX_FAILURES = 3
DONE_LINE = "All questions are answered. You can submit the inspection."
FILE_LINE = "This question needs a photo. Please use the Questions tab for it."
TAB_LINE = "I could not read that as a valid answer. Please use the Questions tab for this one."
WAITING_LINE = "Thanks. Please check the answer on screen and confirm it."
DECISION_WORDS = re.compile(
    r"\b(replace|repair|reject|approve|qualify|escalate|escalation)\b", re.IGNORECASE
)


class Proposer(Protocol):
    async def propose_answer(
        self,
        *,
        inspection_id: int,
        fact_id: str,
        raw_value: Any,
        expected_answer_seq: int,
        on_behalf_of: str,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]: ...


class Extraction(BaseModel):
    is_answer: bool
    value: bool | int | float | str | list[str] | None = None


@dataclass
class Deps:
    reader: ViewReader
    gateway: ModelGateway
    proposer: Proposer
    emit: Callable[[int, BaseModel], None]
    availability: Availability = field(default_factory=Availability)


@dataclass(frozen=True)
class Situation:
    question_id: str
    question_text: str
    fact_id: str
    fact_type: FactType
    unit: str
    options: tuple[str, ...]
    answer_seq: int


def _engine_value(fact_type: FactType, stored: Any) -> Any:
    if fact_type is FactType.NUMBER:
        return Decimal(stored)
    if fact_type is FactType.MULTI_CHOICE:
        return frozenset(stored)
    return stored


async def _read(
    reader: ViewReader, claim_id: int, inspection_id: int
) -> tuple[bool, Situation | None, int]:
    """(open for chat, what the engine asks next or None, answer_seq)."""
    claim = await reader.claim(claim_id)
    inspection = await reader.inspection(inspection_id)
    stored = await reader.rule_set(claim_id)
    if (
        claim is None
        or inspection is None
        or stored is None
        or inspection["claim_id"] != claim_id
        or inspection["mode"] != "chat"
        or claim["status"] != GATHERING
    ):
        return False, None, 0
    seq = int(inspection["answer_seq"])
    rule_set = RuleSet.model_validate(stored)
    facts = {f.id: f for f in rule_set.facts}
    answers = {
        a["fact_id"]: _engine_value(facts[a["fact_id"]].type, a["value"])
        for a in await reader.current_answers(inspection_id)
        if a["fact_id"] in facts
    }
    as_of = claim["as_of_date"]
    when = as_of if isinstance(as_of, date) else date.fromisoformat(str(as_of))
    decision = evaluate(rule_set, answers, when)
    if not isinstance(decision, NextQuestion):
        return True, None, seq
    question = next(q for q in rule_set.questions if q.id == decision.question_id)
    fact = facts[decision.fact_id]
    return (
        True,
        Situation(
            question.id,
            question.text,
            fact.id,
            fact.type,
            fact.unit or "",
            tuple(fact.options),
            seq,
        ),
        seq,
    )


async def current_question(
    reader: ViewReader, claim_id: int, inspection_id: int
) -> tuple[str, str, int] | None:
    """(question id, text, answer_seq) the engine asks next, or None."""
    _, situation, _ = await _read(reader, claim_id, inspection_id)
    return (
        None
        if situation is None
        else (situation.question_id, situation.question_text, situation.answer_seq)
    )


def question_message_id(inspection_id: int, question_id: str, answer_seq: int) -> str:
    return f"q-{inspection_id}-{question_id}-{answer_seq}"


def _ids(state: ChatState) -> list[str]:
    return [str(getattr(m, "id", "") or "") for m in state.get("messages", [])]


def _say(message_id: str, text: str) -> AIMessage:
    return AIMessage(id=message_id, content=text)


def _is_text(fact_type: FactType) -> bool:
    return fact_type is FactType.TEXT


def _confirmation_line(situation: Situation, proposal: dict[str, Any]) -> str:
    value = proposal.get("value")
    if situation.fact_type is FactType.BOOLEAN and isinstance(value, bool):
        return f"I understood: {'Yes' if value else 'No'}. Please confirm it on screen."
    if situation.fact_type is FactType.NUMBER and isinstance(value, str):
        unit = f" {situation.unit}" if situation.unit else ""
        return f"I understood: {value}{unit}. Please confirm it on screen."
    return WAITING_LINE  # free text and choices are shown on screen from the stored record


def _raw_value(value: Any) -> Any:
    return str(value) if isinstance(value, int | float) and not isinstance(value, bool) else value


def _hint(error: dict[str, Any]) -> str:
    details = error.get("details")
    if isinstance(details, list) and details and isinstance(details[0], dict):
        return str(details[0].get("message") or "That answer is not valid.")
    return "That answer is not valid."


def build_chat_graph(saver: BaseCheckpointSaver[Any], deps: Deps) -> Any:
    reader = deps.reader
    prompt = load_prompt(PROMPT_ID)

    async def sync(state: ChatState) -> dict[str, Any]:
        claim_id, iid = state["claim_id"], state["inspection_id"]
        live, situation, seq = await _read(reader, claim_id, iid)
        if not live or state.get("degraded"):
            return {"node": NODE_DONE}
        ids = _ids(state)
        if situation is None:
            done_id = f"done-{iid}-{seq}"
            evaluation = await reader.evaluation(iid)
            if evaluation is None or done_id in ids:
                return {"node": NODE_DONE}
            deps.emit(
                iid,
                RecommendationReady(
                    recommendation_id=str(evaluation["id"]),
                    inspection_id=str(iid),
                    answer_seq=int(evaluation["answer_seq"]),
                ),
            )
            return {"node": NODE_DONE, "messages": [_say(done_id, DONE_LINE)]}
        if situation.fact_type is FactType.FILE:
            file_id = f"file-{iid}-{situation.question_id}-{seq}"
            if file_id in ids:
                return {"node": NODE_INTAKE}
            return {"node": NODE_INTAKE, "messages": [_say(file_id, FILE_LINE)]}
        asked = question_message_id(iid, situation.question_id, seq)
        if asked not in ids:
            return {"node": NODE_INTAKE, "messages": [_say(asked, situation.question_text)]}
        messages = state.get("messages", [])
        last = messages[-1] if messages else None
        # A failed reply waits for an explicit resend; a reconnect never calls the model again.
        waiting = isinstance(last, HumanMessage) and state.get("failed") != str(last.id or "")
        return {"node": "reply" if waiting else NODE_INTAKE}

    async def reply(state: ChatState, config: RunnableConfig) -> dict[str, Any]:
        claim_id, iid = state["claim_id"], state["inspection_id"]
        _, situation, seq = await _read(reader, claim_id, iid)
        human = state["messages"][-1]
        if situation is None or not isinstance(human, HumanMessage):
            return {"node": NODE_INTAKE}
        qid = situation.question_id
        human_id = str(human.id or "")
        try:
            extracted = await deps.gateway.call(
                "chat_intake",
                prompt,
                {
                    "question_text": situation.question_text,
                    "unit": situation.unit or "none",
                    "answer_type": situation.fact_type.value,
                    "options": ", ".join(situation.options) or "none",
                },
                delimit(str(human.content)),
                Extraction,
                reject=None if _is_text(situation.fact_type) else DECISION_WORDS.search,  # type: ignore[arg-type]
            )
        except ModelError as failure:
            deps.availability.failure()
            failures = int(state.get("failures", 0)) + 1
            if isinstance(failure, BudgetExceeded) or failures >= MAX_FAILURES:
                deps.emit(iid, Degraded())
                return {"node": NODE_DONE, "degraded": True, "failures": failures}
            deps.emit(iid, ErrorEvent(code="failed", message=FAILED_LINE))
            return {"node": NODE_INTAKE, "failed": human_id, "failures": failures}
        deps.availability.success()
        if not extracted.is_answer or extracted.value is None:
            text = f"I need an answer to this question: {situation.question_text}"
            return {
                "node": NODE_INTAKE,
                "failed": "",
                "failures": 0,
                "messages": [_say(f"reask-{iid}-{qid}-{seq}-{human_id}", text)],
            }
        user_id = str(config.get("configurable", {}).get("user_id", ""))
        result = await deps.proposer.propose_answer(
            inspection_id=iid,
            fact_id=situation.fact_id,
            raw_value=_raw_value(extracted.value),
            expected_answer_seq=seq,
            on_behalf_of=user_id,
            idempotency_key=f"chat-{iid}-{human_id}",
        )
        if result.get("ok") is True:
            proposal = result["result"]
            pid = str(proposal["id"])
            deps.emit(iid, ProposalCreated(proposal_id=pid, question_id=qid))
            line = _confirmation_line(situation, proposal)
            return {
                "node": "await_confirmation",
                "failed": "",
                "failures": 0,
                "messages": [_say(f"prop-{iid}-{qid}-{seq}-{pid}", line)],
            }
        error = result.get("error") or {}
        if error.get("code") == "Validation":
            prefix = f"hint-{iid}-{qid}-{seq}-"
            attempt = sum(1 for i in _ids(state) if i.startswith(prefix)) + 1
            text = TAB_LINE if attempt >= MAX_ATTEMPTS else _hint(error)
            return {
                "node": NODE_INTAKE,
                "failed": "",
                "failures": 0,
                "messages": [_say(f"{prefix}{attempt}", text)],
            }
        return {
            "node": NODE_INTAKE,
            "failed": "",
            "failures": 0,
        }  # stale or not askable: the next sync re-reads

    async def await_confirmation(state: ChatState) -> dict[str, Any]:
        answer = interrupt({"waiting_for": "confirmation"})  # nothing may happen before this line
        if answer != "rejected":
            return {"node": NODE_INTAKE}
        # The Technician discarded the value in Django: ask the same Question again.
        claim_id, iid = state["claim_id"], state["inspection_id"]
        _, situation, seq = await _read(reader, claim_id, iid)
        proposals = [i for i in _ids(state) if i.startswith(f"prop-{iid}-")]
        if situation is None or not proposals:
            return {"node": NODE_INTAKE}
        text = f"No problem. {situation.question_text}"
        message_id = f"rej-{proposals[-1].removeprefix('prop-')}"
        return {"node": NODE_INTAKE, "messages": [_say(message_id, text)]}

    def after_sync(state: ChatState) -> str:
        return "reply" if state.get("node") == "reply" else END

    def after_reply(state: ChatState) -> str:
        return "await_confirmation" if state.get("node") == "await_confirmation" else END

    builder: Any = StateGraph(ChatState)
    builder.add_node("sync", sync)
    builder.add_node("reply", reply)
    builder.add_node("await_confirmation", await_confirmation)
    builder.add_edge(START, "sync")
    builder.add_conditional_edges("sync", after_sync, ["reply", END])
    builder.add_conditional_edges("reply", after_reply, ["await_confirmation", END])
    builder.add_edge("await_confirmation", "sync")
    return builder.compile(checkpointer=saver)


__all__ = ["BaseMessage", "Deps", "build_chat_graph", "current_question", "GATHERING"]
