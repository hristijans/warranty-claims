"""The approval check: the only definition of "ready to approve".

The Review view reads it through `GET /approval-check`; Story 3.6's approve command calls
`approval_check` in its own transaction. It reads and returns, and writes nothing.
"""

from typing import Literal

from ninja import Schema

from engine import RuleSet, RuleSetInvalid, content_hash, validate_rule_set

from . import ruleset as logic
from .flags import analyze
from .models import PolicyVersion, ReviewMark

GateCode = Literal[
    "no_rules",
    "no_pairs",
    "invalid_rule_set",
    "not_reviewed",
    "unresolved_ambiguities",
    "unacknowledged_findings",
    "unreachable_facts",
]


Target = Literal["rule", "question", "fact", "finding", "version"]


class Gate(Schema):
    code: GateCode
    label: str
    count: int
    # What the ids name, so a client knows where to send the Admin to the first one.
    target: Target
    ids: list[str]
    detail: str | None = None


class ApprovalCheck(Schema):
    upload_id: str
    version_status: str
    ready: bool
    gates: list[Gate]


def _plural(count: int, one: str, many: str) -> str:
    return f"{count} {one if count == 1 else many}"


def unreachable_facts(rule_set: RuleSet) -> list[str]:
    """Facts a condition or trigger reads that no Question asks, so no Answer can fill them."""
    asked = {q.fact_id for q in rule_set.questions}
    read = {
        t.fact_id
        for condition in [r.condition for r in rule_set.rules]
        + [q.trigger for q in rule_set.questions if q.trigger is not None]
        for t in logic.leaf_terms(condition)
    }
    return [f.id for f in rule_set.facts if f.id in read and f.id not in asked]


def approval_check(version: PolicyVersion, rule_set: RuleSet, upload_id: str) -> ApprovalCheck:
    gates: list[Gate] = []

    def add(
        code: GateCode, label: str, target: Target, ids: list[str], detail: str | None = None
    ) -> None:
        gates.append(
            Gate(
                code=code,
                label=label,
                count=len(ids) or 1,
                target=target,
                ids=ids,
                detail=detail,
            )
        )

    if not rule_set.rules:
        add("no_rules", "No rules yet", "version", [])
    if not version.upload.battery_types.exists():
        add("no_pairs", "No brand and battery type covered", "version", [])
    try:
        validate_rule_set(rule_set)
    except RuleSetInvalid as exc:
        first = exc.violations[0]
        add(
            "invalid_rule_set",
            "Rule set is not valid",
            "version",
            [first.object_id],
            str(first.code),
        )

    marks = dict(ReviewMark.objects.filter(version=version).values_list("item_id", "reviewed_hash"))
    unreviewed: list[tuple[Target, str]] = [
        ("rule", r.id) for r in rule_set.rules if marks.get(r.id) != content_hash(r)
    ]
    unreviewed += [
        ("question", q.id)
        for q in logic.questions_ordered(rule_set)
        if marks.get(q.id) != content_hash(q)
    ]
    if unreviewed:
        n = len(unreviewed)
        add(
            "not_reviewed",
            f"{_plural(n, 'item', 'items')} not reviewed",
            unreviewed[0][0],
            [i for _, i in unreviewed],
        )

    state = analyze(version, rule_set).flags
    if state.ambiguities:
        n = len(state.ambiguities)
        add(
            "unresolved_ambiguities",
            f"{_plural(n, 'ambiguity', 'ambiguities')} unresolved",
            state.ambiguities[0].kind,
            [a.item_id for a in state.ambiguities],
        )
    if state.findings:
        n = len(state.findings)
        add(
            "unacknowledged_findings",
            f"{_plural(n, 'range finding', 'range findings')} not resolved",
            "finding",
            [f.finding_id for f in state.findings],
        )

    unreachable = unreachable_facts(rule_set)
    if unreachable:
        n = len(unreachable)
        add(
            "unreachable_facts",
            f"{_plural(n, 'fact', 'facts')} no question asks",
            "fact",
            unreachable,
        )

    return ApprovalCheck(
        upload_id=upload_id, version_status=version.status, ready=not gates, gates=gates
    )
