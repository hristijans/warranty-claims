"""The tools a model may use. Each is a proposal or a read, never a decision (AD-6, AD-9).

A `propose` tool maps to a Django command that stores a pending Proposal. A `read` tool maps to a
purpose-built `ai_read` view. Confirming, submitting and deciding are user commands and have no
tool; a test fails the build if any tool points at them.
"""

from dataclasses import dataclass
from typing import Literal

# The only commands a tool may reach, and the only views it may read.
PROPOSE_COMMANDS = frozenset({"proposal.propose"})
READ_VIEWS = frozenset({"claim", "inspection", "pinned_rule_set", "current_answer"})


@dataclass(frozen=True)
class ToolSpec:
    name: str
    kind: Literal["propose", "read"]
    target: str  # a command name for propose, a view name for read


TOOLS: tuple[ToolSpec, ...] = (
    ToolSpec("propose_answer", "propose", "proposal.propose"),
    ToolSpec("read_inspection_state", "read", "inspection"),
    ToolSpec("read_current_answers", "read", "current_answer"),
)


def check(tools: tuple[ToolSpec, ...] = TOOLS) -> None:
    """Raise if a tool maps to anything but a propose command or a read-only view."""
    for tool in tools:
        if tool.kind == "propose" and tool.target in PROPOSE_COMMANDS:
            continue
        if tool.kind == "read" and tool.target in READ_VIEWS:
            continue
        raise ValueError(f"tool {tool.name!r} maps to {tool.target!r}, which no tool may reach")
