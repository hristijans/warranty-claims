"""The approval check: the only definition of "ready to approve".

The Review view reads it through `GET /approval-check`; Story 3.6's approve command calls
`approval_check` in its own transaction. It reads and returns, and writes nothing.
"""

import hashlib
import json
from dataclasses import dataclass
from typing import Literal

from ninja import Schema

from engine import RuleSet, RuleSetInvalid, content_hash, validate_rule_set

from . import ruleset as logic
from .flags import analyze
from .models import PolicyCoverage, PolicyVersion, ReviewMark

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


class QuestionDiff(Schema):
    brand: str
    battery_type: str
    active_version_id: str


class ApprovalCheck(Schema):
    upload_id: str
    version_status: str
    ready: bool
    gates: list[Gate]
    # What the Admin saw; the approve command refuses if either has moved on.
    rule_set_hash: str
    coverage_token: str
    question_diffs: list[QuestionDiff]
    brand: str
    battery_types: list[str]
    replaces_active: bool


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


@dataclass(frozen=True)
class Pair:
    brand_id: int
    type_id: int
    brand: str
    battery_type: str


def pairs_of(version: PolicyVersion) -> list[Pair]:
    """The brand and battery-type pairs this version covers, in the sorted order used for locks."""
    upload = version.upload
    return sorted(
        (
            Pair(upload.brand_id, t.pk, upload.brand.name, t.name)
            for t in upload.battery_types.all()
        ),
        key=lambda p: (p.brand_id, p.type_id),
    )


def current_coverage(pairs: list[Pair], *, lock: bool = False) -> dict[tuple[int, int], int]:
    """Active version id per pair; `lock` takes FOR UPDATE row locks in sorted pair order."""
    rows = PolicyCoverage.objects.filter(
        brand_id__in={p.brand_id for p in pairs}, battery_type_id__in={p.type_id for p in pairs}
    ).order_by("brand_id", "battery_type_id")
    if lock:
        rows = rows.select_for_update()
    wanted = {(p.brand_id, p.type_id) for p in pairs}
    return {
        (r.brand_id, r.battery_type_id): r.version_id
        for r in rows
        if (r.brand_id, r.battery_type_id) in wanted
    }


def coverage_token(pairs: list[Pair], covered: dict[tuple[int, int], int]) -> str:
    return ";".join(
        f"{p.brand_id}/{p.type_id}:{covered.get((p.brand_id, p.type_id), 0)}" for p in pairs
    )


def rule_set_hash(version: PolicyVersion) -> str:
    raw = json.dumps(version.rule_set, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()


def _question_signatures(rule_set: RuleSet) -> set[tuple[str, str, str, tuple[str, ...], str]]:
    facts = {f.id: f for f in rule_set.facts}
    return {
        (
            q.text,
            facts[q.fact_id].name,
            str(facts[q.fact_id].type),
            tuple(facts[q.fact_id].options),
            logic.summarize(rule_set, q.trigger) if q.trigger else "",
        )
        for q in rule_set.questions
    }


def question_diffs(
    version: PolicyVersion,
    rule_set: RuleSet,
    pairs: list[Pair],
    covered: dict[tuple[int, int], int],
) -> list[QuestionDiff]:
    """Pairs whose Active version asks different Questions than this one."""
    mine = _question_signatures(rule_set)
    active = {v.pk: v for v in PolicyVersion.objects.filter(pk__in=set(covered.values()))}
    diffs = []
    for p in pairs:
        other = active.get(covered.get((p.brand_id, p.type_id), 0))
        if other is None or other.pk == version.pk:
            continue
        if _question_signatures(logic.load(other.rule_set)) != mine:
            diffs.append(
                QuestionDiff(
                    brand=p.brand, battery_type=p.battery_type, active_version_id=str(other.pk)
                )
            )
    return diffs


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
    pairs = pairs_of(version)
    if not pairs:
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

    covered = current_coverage(pairs)
    return ApprovalCheck(
        upload_id=upload_id,
        version_status=version.status,
        ready=not gates,
        gates=gates,
        rule_set_hash=rule_set_hash(version),
        coverage_token=coverage_token(pairs, covered),
        question_diffs=question_diffs(version, rule_set, pairs, covered),
        brand=version.upload.brand.name,
        battery_types=[p.battery_type for p in pairs],
        replaces_active=bool(covered),
    )
