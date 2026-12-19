"""The policy compilation graph (Story 9.2).

read_clauses -> draft -> validate -> range_check -> index -> END. The graph owns the order of
steps and how many the agent may take; the model only picks the next tool call, as
schema-validated output, and every model call is audited before its result is used. The graph
writes only through the Story 9.1 commands and never changes a Policy status: the task that runs
it reports the end of the run and Django moves the status.
"""

import logging
from dataclasses import dataclass, field
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, ValidationError

from ai_service.drafting import tools
from ai_service.drafting.client import DraftClient
from ai_service.drafting.index import ClauseIndex, IndexedClause, IndexStore
from ai_service.models.errors import AuditUnavailable, ModelError
from ai_service.models.gateway import ModelGateway
from ai_service.prompts import load_prompt
from engine import RuleSet, RuleSetInvalid, analyze_ranges, validate_rule_set

log = logging.getLogger(__name__)

PROMPT_ID = "policy_draft.v1"
TASK = "policy_draft"
EMBED_TASK = "policy_embed"
MAX_STEPS = 80
MAX_CONSECUTIVE_ERRORS = 8
MAX_NUDGES = 2
AUDIT_RETRIES = 3
OPEN, CLOSE = "<policy_clause", "</policy_clause>"
FULL_NOTE = "You are given every clause of the policy."
RAG_NOTE = "You are given clause ids and labels only. Use search_clauses to read the text you need."


class Step(BaseModel):
    tool: str
    args: dict[str, Any] = {}


class DraftFailed(Exception):
    """The run cannot continue; `reason` is one of the finish command's reasons."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class DraftState(TypedDict, total=False):
    clauses: list[dict[str, str]]
    index: ClauseIndex | None
    embedding_model: str
    transcript: list[str]
    steps: int
    done: bool
    problems: int
    findings: int
    failed: str


@dataclass
class Deps:
    client: DraftClient
    gateway: ModelGateway
    upload_id: int
    run_id: str
    on_behalf_of: str
    mode: str = "full"
    store: IndexStore | None = None
    sent: list[tuple[str, str]] = field(default_factory=list)  # (tool, route) for tests


def delimit(clause: dict[str, str]) -> str:
    """The clause as the model sees it. The delimiters cannot be forged from inside the text."""
    text = clause["text"].replace(OPEN, "").replace(CLOSE, "")
    return f'{OPEN} id="{clause["id"]}" label="{clause["label"]}">\n{text}\n{CLOSE}'


def _user_text(state: DraftState, mode: str) -> str:
    clauses = state.get("clauses", [])
    if mode == "rag":
        listing = "\n".join(f"clause id={c['id']} label={c['label']}" for c in clauses)
    else:
        listing = "\n".join(delimit(c) for c in clauses)
    seen = "\n".join(state.get("transcript", [])[-40:]) or "(nothing yet)"
    return f"{listing}\n\nResults so far:\n{seen}\n\nName the next tool."


def build_graph(deps: Deps) -> Any:
    names = sorted(tools.RAG_MODE_TOOLS if deps.mode == "rag" else tools.FULL_MODE_TOOLS)
    variables = {
        "mode_note": RAG_NOTE if deps.mode == "rag" else FULL_NOTE,
        "available_tools": ", ".join([*names, "finish"]),
    }
    subject = f"policy_upload:{deps.upload_id}"

    async def read_clauses(state: DraftState) -> DraftState:
        context = await deps.client.context(deps.upload_id, deps.run_id, deps.on_behalf_of)
        clauses = [dict(c) for c in context["clauses"]]
        update: DraftState = {"clauses": clauses, "transcript": [], "steps": 0}
        if deps.mode == "rag":
            model, vectors = await deps.gateway.embed(
                EMBED_TASK, [c["text"] for c in clauses], subject=subject
            )
            update["embedding_model"] = model
            update["index"] = ClauseIndex(
                [
                    IndexedClause(c["id"], c["label"], c["text"], tuple(v))
                    for c, v in zip(clauses, vectors, strict=True)
                ]
            )
        return update

    async def search(state: DraftState, query: str) -> str:
        index = state.get("index")
        if index is None:
            return "error: search is not available"
        _, vectors = await deps.gateway.embed(EMBED_TASK, [query[:500]], subject=subject)
        hits = index.search(vectors[0])
        return (
            "\n".join(delimit({"id": h.id, "label": h.label, "text": h.text}) for h in hits)
            or "no match"
        )

    async def next_step(state: DraftState) -> Step:
        for attempt in range(AUDIT_RETRIES):
            try:
                step: Step = await deps.gateway.call(
                    TASK,
                    load_prompt(PROMPT_ID),
                    variables,
                    _user_text(state, deps.mode),
                    Step,
                    subject=subject,
                )
                return step
            except AuditUnavailable:
                if attempt == AUDIT_RETRIES - 1:
                    raise
        raise AuditUnavailable("unreachable")

    async def draft(state: DraftState) -> DraftState:
        transcript = list(state.get("transcript", []))
        errors = steps = created = refused = rules = nudges = 0
        done = False
        try:
            while steps < MAX_STEPS and not done:
                steps += 1
                try:
                    step = await next_step({**state, "transcript": transcript})
                except ModelError as exc:
                    raise DraftFailed(_reason(exc)) from exc
                log.info("draft %s step %d: %s", deps.run_id, steps, step.tool)
                if step.tool == "finish":
                    if created == 0 and refused > 0:
                        # Giving up after refusals with nothing accepted is not a finished draft.
                        transcript.append(
                            f"step {steps}: finish refused: nothing was accepted yet; "
                            "fix the refused proposals above and retry"
                        )
                        errors += 1
                        if errors >= MAX_CONSECUTIVE_ERRORS:
                            raise DraftFailed("invalid")
                        continue
                    if rules == 0 and nudges < MAX_NUDGES:
                        # A draft without a single rule decides nothing; ask once or twice more.
                        nudges += 1
                        transcript.append(
                            f"step {steps}: finish refused: no rule has been accepted yet. "
                            "Propose a rule for each clause that decides replace, repair or "
                            "reject, using the fact ids above, then finish."
                        )
                        continue
                    done = True
                    break
                spec = tools.by_name(step.tool, deps.mode)
                if spec is None:
                    # Not a tool of this agent (an injected "approve" lands here): ignored.
                    transcript.append(f"step {steps}: {step.tool[:40]!r} is not a tool")
                    errors += 1
                elif spec.kind == "read":
                    text = (
                        await search(state, str(step.args.get("query", "")))
                        if spec.name == "search_clauses"
                        else "\n".join(delimit(c) for c in state.get("clauses", []))
                    )
                    transcript.append(f"step {steps}: {spec.name} ->\n{text}")
                    errors = 0
                else:
                    envelope = await deps.client.propose(
                        deps.upload_id,
                        spec.path,
                        step.args,
                        run_id=deps.run_id,
                        prompt_id=PROMPT_ID,
                        on_behalf_of=deps.on_behalf_of,
                        key=f"draft-{deps.upload_id}-{deps.run_id}-draft-{steps}",
                    )
                    deps.sent.append((spec.name, spec.path))
                    if envelope.get("ok"):
                        result = envelope["result"]
                        transcript.append(
                            f"step {steps}: {spec.name} -> {result['status']} {result['item_id']}"
                        )
                        errors = 0
                        created += 1
                        rules += spec.name == "propose_rule"
                    else:
                        error = envelope.get("error", {})
                        if error.get("code") == "ForbiddenPrincipal":
                            raise DraftFailed("error")
                        reason = f"{error.get('message')} {error.get('details') or ''}"[:300]
                        log.warning("draft %s: %s refused: %s", deps.run_id, spec.name, reason)
                        transcript.append(f"step {steps}: {spec.name} refused: {reason}")
                        errors += 1
                        refused += 1
                if errors >= MAX_CONSECUTIVE_ERRORS:
                    raise DraftFailed("invalid")
        except DraftFailed as exc:
            return {"failed": exc.reason, "transcript": transcript, "steps": steps}
        return {"transcript": transcript, "steps": steps, "done": done}

    async def validate(state: DraftState) -> DraftState:
        """Run the engine's check on what the commands stored. A problem is flagged for the Admin
        on the item it names; nothing is fixed or removed."""
        if state.get("failed"):
            return {}
        context = await deps.client.context(deps.upload_id, deps.run_id, deps.on_behalf_of)
        try:
            validate_rule_set(RuleSet.model_validate(context["rule_set"]))
        except ValidationError:
            return {"failed": "invalid"}
        except RuleSetInvalid as exc:
            flagged = 0
            for v in exc.violations:
                if v.object_kind not in ("rule", "question"):
                    continue
                await deps.client.propose(
                    deps.upload_id,
                    "ambiguities",
                    {"item_id": v.object_id, "note": f"Check this item: {v.message}"[:300]},
                    run_id=deps.run_id,
                    prompt_id=PROMPT_ID,
                    on_behalf_of=deps.on_behalf_of,
                    key=f"draft-{deps.upload_id}-{deps.run_id}-validate-{v.object_id}-{v.code}",
                )
                flagged += 1
            return {"problems": len(exc.violations)}
        return {"problems": 0}

    async def range_check(state: DraftState) -> DraftState:
        """Gap and overlap findings are reported by the review itself; here they are counted."""
        if state.get("failed"):
            return {}
        context = await deps.client.context(deps.upload_id, deps.run_id, deps.on_behalf_of)
        try:
            analysis = analyze_ranges(RuleSet.model_validate(context["rule_set"]))
        except ValidationError:
            return {"findings": 0}
        return {"findings": len(analysis.findings)}

    async def index(state: DraftState) -> DraftState:
        """Persist the retrieval index. Never touches a Policy status."""
        built = state.get("index")
        if state.get("failed") or deps.mode != "rag" or built is None or deps.store is None:
            return {}
        await deps.store.save(
            deps.upload_id,
            deps.run_id,
            state.get("embedding_model", ""),
            list(built._clauses),
        )
        return {}

    graph = StateGraph(DraftState)
    graph.add_node("read_clauses", read_clauses)
    graph.add_node("draft", draft)
    graph.add_node("validate", validate)
    graph.add_node("range_check", range_check)
    graph.add_node("index", index)
    graph.add_edge(START, "read_clauses")
    graph.add_edge("read_clauses", "draft")
    graph.add_edge("draft", "validate")
    graph.add_edge("validate", "range_check")
    graph.add_edge("range_check", "index")
    graph.add_edge("index", END)
    return graph.compile()


def _reason(exc: ModelError) -> str:
    from ai_service.models.errors import BudgetExceeded, ModelCallFailed

    if isinstance(exc, BudgetExceeded):
        return "budget"
    if isinstance(exc, ModelCallFailed):
        return "model"
    if isinstance(exc, AuditUnavailable):
        return "error"
    return "model"


async def run(deps: Deps) -> DraftState:
    """Run the graph. Raises `DraftFailed` for any failure; the caller reports it."""
    try:
        state: DraftState = await build_graph(deps).ainvoke({})
    except DraftFailed:
        raise
    except ModelError as exc:  # the embedding call, or an audit that never went through
        raise DraftFailed(_reason(exc)) from exc
    if state.get("failed"):
        raise DraftFailed(state["failed"])
    return state
