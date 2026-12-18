"""The events the stream sends: one discriminated union, exported to the TypeScript client.

No event carries an Outcome, an Outcome word or a clause (AD-13). A recommendation is only
announced by id; the client fetches it from Django.
"""

import json
import re
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, model_validator

OUTCOME_WORDS = re.compile(
    r"\b(replace|repair|reject|approve|qualify|escalate|escalation)\b", re.IGNORECASE
)


DEGRADED_LINE = "Chat is unavailable. Use the Questions tab."
FAILED_LINE = "The assistant could not reply. Try again."


class _Event(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AgentMessage(_Event):
    type: Literal["agent_message"] = "agent_message"
    message_id: str
    role: Literal["agent", "technician"] = "agent"
    text: str

    @model_validator(mode="after")
    def _no_outcome_words(self) -> "AgentMessage":
        if self.role == "agent" and OUTCOME_WORDS.search(self.text):
            raise ValueError("an agent message may not state an Outcome")
        return self


class ProposalCreated(_Event):
    type: Literal["proposal_created"] = "proposal_created"
    proposal_id: str
    question_id: str


class RecommendationReady(_Event):
    type: Literal["recommendation_ready"] = "recommendation_ready"
    recommendation_id: str
    inspection_id: str
    answer_seq: int


class Typing(_Event):
    type: Literal["typing"] = "typing"


class ErrorEvent(_Event):
    type: Literal["error"] = "error"
    code: Literal[
        "too_long", "empty", "unavailable", "blocked", "closed", "invalid", "failed", "degraded"
    ]
    message: str


class Degraded(_Event):
    type: Literal["degraded"] = "degraded"
    message: str = DEGRADED_LINE


class AuthExpired(_Event):
    type: Literal["auth_expired"] = "auth_expired"


ChatEvent = Annotated[
    AgentMessage
    | ProposalCreated
    | RecommendationReady
    | Typing
    | ErrorEvent
    | Degraded
    | AuthExpired,
    Field(discriminator="type"),
]
_ADAPTER: TypeAdapter[Any] = TypeAdapter(ChatEvent)


def agent_text(message_id: str, text: str) -> AgentMessage | ErrorEvent:
    """An agent message, or an error event when the text would state an Outcome."""
    try:
        return AgentMessage(message_id=message_id, text=text)
    except ValueError:
        return ErrorEvent(code="blocked", message="That message was withheld.")


def sse(event: BaseModel, event_id: int | None = None) -> str:
    head = f"id: {event_id}\n" if event_id is not None else ""
    return f"{head}event: {event.model_dump()['type']}\ndata: {event.model_dump_json()}\n\n"


def openapi_document() -> dict[str, Any]:
    """An OpenAPI 3.1 document holding the event union, for the TypeScript generator."""
    schema = _ADAPTER.json_schema(ref_template="#/components/schemas/{model}")
    defs = schema.pop("$defs", {})
    return {
        "openapi": "3.1.0",
        "info": {"title": "chat events", "version": "1"},
        "paths": {},
        "components": {"schemas": {**defs, "ChatEvent": schema}},
    }


if __name__ == "__main__":
    print(json.dumps(openapi_document(), indent=2, sort_keys=True))
