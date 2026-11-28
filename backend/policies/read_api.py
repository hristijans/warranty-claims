"""Read-only views of a Rule Set: the editor's read model and its range findings."""

from typing import Any, Literal

from django.http import HttpRequest
from ninja import Router, Schema

from commands.errors import ErrorEnvelope
from engine import Interval, analyze_ranges

from . import editor
from . import ruleset as logic
from .editor import RuleSetEnvelope

router = Router()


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


class PartialFact(Schema):
    fact_id: str
    fact_name: str


class FindingsOut(Schema):
    upload_id: str
    findings: list[FindingOut]
    # Facts where a Rule could not be analysed: gaps may be hidden for them.
    not_fully_analyzed: list[PartialFact]


class FindingsEnvelope(Schema):
    ok: Literal[True] = True
    result: FindingsOut


@router.get(
    "/policy-uploads/{upload_id}/range-findings",
    response={200: FindingsEnvelope, 403: ErrorEnvelope, 422: ErrorEnvelope},
    auth=editor.admin,
)
def get_range_findings(request: HttpRequest, upload_id: str) -> dict[str, Any]:
    """Read-only: recomputed from the stored Rule Set on every call; nothing is written."""
    upload, _attempt, version = editor.ready_rule_set(upload_id)
    rule_set = logic.load(version.rule_set)
    facts = {f.id: f for f in rule_set.facts}
    summaries: dict[str, str] = {}

    def summary(rid: str) -> str:
        if rid not in summaries:
            rule = next(r for r in rule_set.rules if r.id == rid)
            summaries[rid] = logic.summarize(rule_set, rule.condition)
        return summaries[rid]

    analysis = analyze_ranges(rule_set)
    out = [
        FindingOut(
            finding_id=f.finding_id,
            kind=f.kind,
            fact_id=f.fact_id,
            fact_name=facts[f.fact_id].name,
            unit=facts[f.fact_id].unit,
            interval=f.interval,
            rules=[FindingRule(id=rid, summary=summary(rid)) for rid in f.rule_ids],
        )
        for f in analysis.findings
    ]
    partial = [PartialFact(fact_id=i, fact_name=facts[i].name) for i in analysis.not_fully_analyzed]
    result = FindingsOut(upload_id=str(upload.pk), findings=out, not_fully_analyzed=partial)
    return {"ok": True, "result": result}


@router.get(
    "/policy-uploads/{upload_id}/rule-set",
    response={200: RuleSetEnvelope, 403: ErrorEnvelope, 422: ErrorEnvelope},
    auth=editor.admin,
)
def get_rule_set(request: HttpRequest, upload_id: str) -> dict[str, Any]:
    return {"ok": True, "result": editor.read_model(upload_id)}
