"""Workflow checkpoints (AD-4). A checkpoint is a place to resume, never a record of the claim.

It holds the claim id, inspection id, node position, chat messages and the reply-failure marker
(failed message id, count, degraded), and nothing else. State
that matters is read from Django's views each time; a missing or odd checkpoint is rebuilt from
the Claim's status rather than failing.
"""

from typing import Annotated, Any, NotRequired, TypedDict

from langchain_core.messages import BaseMessage
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.graph.message import add_messages
from psycopg_pool import AsyncConnectionPool

from .views import ViewReader

ALLOWED_KEYS = frozenset(
    {"claim_id", "inspection_id", "node", "messages", "failed", "failures", "degraded"}
)
NODE_INTAKE = "intake"
NODE_DONE = "done"


class ChatState(TypedDict):
    claim_id: int
    inspection_id: int
    node: str
    messages: Annotated[list[BaseMessage], add_messages]
    failed: NotRequired[
        str
    ]  # id of the Technician message whose reply failed; only a resend retries it
    failures: NotRequired[int]  # consecutive failed replies
    degraded: NotRequired[bool]  # chat is closed for this attempt; the Questions tab carries on


def make_checkpointer(pool: AsyncConnectionPool[Any]) -> AsyncPostgresSaver:
    """The tables already exist (a migration made them); the runtime role cannot create tables,
    so `setup()` is never called."""
    return AsyncPostgresSaver(pool)


def thread_id(claim_id: int, inspection_id: int) -> str:
    return f"claim-{claim_id}-inspection-{inspection_id}"


def _node_for(status: str) -> str:
    return NODE_INTAKE if status in {"opened", "gathering_evidence"} else NODE_DONE


async def load_or_rebuild(
    saver: AsyncPostgresSaver, reader: ViewReader, claim_id: int, inspection_id: int
) -> ChatState | None:
    """The stored state if it is usable, else a fresh one built from the Claim's status.

    Returns None when the claim or inspection is not visible (deleted, or not this claim's).
    """
    claim = await reader.claim(claim_id)
    inspection = await reader.inspection(inspection_id)
    if claim is None or inspection is None or inspection["claim_id"] != claim_id:
        return None
    stored = await saver.aget_tuple(
        {"configurable": {"thread_id": thread_id(claim_id, inspection_id)}}
    )
    values: dict[str, Any] = stored.checkpoint["channel_values"] if stored else {}
    if (
        values
        and set(values) <= ALLOWED_KEYS | {"__start__"}
        and values.get("claim_id") == claim_id
        and values.get("inspection_id") == inspection_id
        and isinstance(values.get("messages"), list)
    ):
        # The node position is trusted only while the Claim still expects intake.
        node = values.get("node", NODE_INTAKE)
        return ChatState(
            claim_id=claim_id,
            inspection_id=inspection_id,
            node=node if _node_for(str(claim["status"])) == NODE_INTAKE else NODE_DONE,
            messages=values["messages"],
            failed=str(values.get("failed", "")),
            failures=int(values.get("failures", 0)),
            degraded=bool(values.get("degraded", False)),
        )
    return ChatState(
        claim_id=claim_id,
        inspection_id=inspection_id,
        node=_node_for(str(claim["status"])),
        messages=[],
    )
