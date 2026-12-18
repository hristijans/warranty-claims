"""The tools the drafting agent may use. Each one proposes or reads, none decides (AD-6).

A `propose` tool maps to one narrow Django command that validates the payload and marks the item
as drafted by the agent. A `read` tool maps to a read-only query. Approving, reviewing,
resolving, deleting and status changes have no tool, and `check` fails the build if one appears.
"""

from dataclasses import dataclass
from typing import Literal

PROPOSE_COMMANDS = frozenset(
    {
        "draft.propose_fact",
        "draft.propose_question",
        "draft.propose_rule",
        "draft.propose_guidance",
        "draft.flag_ambiguity",
    }
)
READ_VIEWS = frozenset({"draft_context", "clause_search"})


@dataclass(frozen=True)
class ToolSpec:
    name: str
    kind: Literal["propose", "read"]
    target: str  # a command name for propose, a read-only query name for read
    path: str = ""  # the internal route a propose tool posts to, below the policy's draft root


TOOLS: tuple[ToolSpec, ...] = (
    ToolSpec("propose_fact", "propose", "draft.propose_fact", "facts"),
    ToolSpec("propose_question", "propose", "draft.propose_question", "questions"),
    ToolSpec("propose_rule", "propose", "draft.propose_rule", "rules"),
    ToolSpec("propose_guidance", "propose", "draft.propose_guidance", "guidance"),
    ToolSpec("flag_ambiguity", "propose", "draft.flag_ambiguity", "ambiguities"),
    ToolSpec("read_clauses", "read", "draft_context"),
    ToolSpec("search_clauses", "read", "clause_search"),
)

# Tools the model may name in each mode. `search_clauses` exists only when retrieval is on.
FULL_MODE_TOOLS = frozenset(t.name for t in TOOLS if t.name != "search_clauses")
RAG_MODE_TOOLS = frozenset(t.name for t in TOOLS)


def check(tools: tuple[ToolSpec, ...] = TOOLS) -> None:
    """Raise if a tool maps to anything but a `propose_*`/`flag_ambiguity` command or a read."""
    for tool in tools:
        if tool.kind == "propose" and tool.target in PROPOSE_COMMANDS:
            continue
        if tool.kind == "read" and tool.target in READ_VIEWS:
            continue
        raise ValueError(f"tool {tool.name!r} maps to {tool.target!r}, which no tool may reach")


def by_name(name: str, mode: str) -> ToolSpec | None:
    allowed = RAG_MODE_TOOLS if mode == "rag" else FULL_MODE_TOOLS
    return next((t for t in TOOLS if t.name == name and name in allowed), None)
