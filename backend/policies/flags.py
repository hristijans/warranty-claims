"""What still blocks approval: unresolved worklist items and unacknowledged range findings.

`flag_state` is the only definition of "clear of flags". The Review header reads its counts and
Story 3.5's approval check calls it. Nothing here reaches the engine.
"""

from typing import Literal

from ninja import Schema

from engine import Interval, RuleSet, analyze_ranges

from . import ruleset as logic
from .models import FindingAck, PolicyVersion, WorklistItem


class FindingRule(Schema):
    id: str
    summary: str


class FindingOut(Schema):
    finding_id: str
    kind: Literal["gap", "overlap"]
    fact_id: str
    fact_name: str
    unit: str | None
    interval: Interval
    rules: list[FindingRule]
    acknowledged: bool


class PartialFact(Schema):
    fact_id: str
    fact_name: str


class OpenAmbiguity(Schema):
    flag_id: str
    item_id: str
    kind: Literal["rule", "question"]
    note: str


class OpenFinding(Schema):
    finding_id: str
    kind: Literal["gap", "overlap"]
    fact_name: str


class FlagState(Schema):
    ambiguities: list[OpenAmbiguity]
    findings: list[OpenFinding]
    clear: bool


class Analysis(Schema):
    findings: list[FindingOut]
    not_fully_analyzed: list[PartialFact]
    flags: FlagState


def analyze(version: PolicyVersion, rule_set: RuleSet) -> Analysis:
    """Findings now reported by the engine, whether each is acknowledged, and the flag state."""
    facts = {f.id: f for f in rule_set.facts}
    summaries: dict[str, str] = {}

    def summary(rid: str) -> str:
        if rid not in summaries:
            rule = next(r for r in rule_set.rules if r.id == rid)
            summaries[rid] = logic.summarize(rule_set, rule.condition)
        return summaries[rid]

    acked = set(FindingAck.objects.filter(version=version).values_list("finding_id", flat=True))
    analysis = analyze_ranges(rule_set)
    findings = [
        FindingOut(
            finding_id=f.finding_id,
            kind=f.kind,
            fact_id=f.fact_id,
            fact_name=facts[f.fact_id].name,
            unit=facts[f.fact_id].unit,
            interval=f.interval,
            rules=[FindingRule(id=rid, summary=summary(rid)) for rid in f.rule_ids],
            acknowledged=f.finding_id in acked,
        )
        for f in analysis.findings
    ]
    present = {r.id for r in rule_set.rules} | {q.id for q in rule_set.questions}
    ambiguities = [
        OpenAmbiguity(flag_id=str(w.pk), item_id=w.item_id, kind=w.kind, note=w.note)
        for w in WorklistItem.objects.filter(version=version, resolved=False)
        if w.item_id in present
    ]
    open_findings = [
        OpenFinding(finding_id=f.finding_id, kind=f.kind, fact_name=f.fact_name)
        for f in findings
        if not f.acknowledged
    ]
    return Analysis(
        findings=findings,
        not_fully_analyzed=[
            PartialFact(fact_id=i, fact_name=facts[i].name) for i in analysis.not_fully_analyzed
        ],
        flags=FlagState(
            ambiguities=ambiguities,
            findings=open_findings,
            clear=not ambiguities and not open_findings,
        ),
    )


def flag_state(version: PolicyVersion, rule_set: RuleSet) -> FlagState:
    return analyze(version, rule_set).flags
