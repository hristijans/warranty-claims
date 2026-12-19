"""The Builder's evaluation operations (Stories 10.1-10.4).

Everything here takes the calling principal and refuses anyone but a Builder, so the management
commands and the pipeline endpoints share one gate.
"""

import hashlib
import uuid
from datetime import date
from pathlib import Path
from typing import Any, cast

from django.conf import settings
from django.db import transaction
from django.db.models import Max
from django.utils import timezone

from accounts.errors import ForbiddenPrincipal
from catalog.models import BatteryType
from commands.errors import CommandError, validation_error
from commands.models import AuditEntry
from commands.principal import KIND_BUILDER, Principal
from engine import ENGINE_VERSION, RuleSet, RuleSetInvalid, validate_rule_set
from policies import ruleset as logic
from policies.models import Policy, PolicyCoverage, PolicyVersion

from . import classify as c
from .models import EXPECTED, TAGS, EvalCase, EvalResult, EvalRun, EvalRunStatus, EvalRunType
from .runner import run_all

BUILDER = Principal(kind=KIND_BUILDER, id="builder")


def require_builder(principal: Principal) -> None:
    if principal.kind != KIND_BUILDER:
        raise ForbiddenPrincipal


def _audit(principal: Principal, command: str, target: str, before: Any, after: Any) -> None:
    AuditEntry.objects.create(
        principal_kind=principal.kind,
        principal_id=principal.id,
        on_behalf_of="",
        command=command,
        target_type="eval",
        target_id=target,
        before=before,
        after=after,
        idempotency_key=f"cli-{uuid.uuid4().hex}",
    )


def _policy(policy_id: int) -> Policy:
    found = Policy.objects.filter(pk=policy_id).first()
    if found is None:
        raise validation_error("Policy does not exist", "policy")
    result: Policy = found
    return result


def latest_cases(policy: Policy) -> list[EvalCase]:
    """The newest version of every case key of the policy."""
    newest = EvalCase.objects.filter(policy=policy).values("key").annotate(v=Max("version"))
    return [
        EvalCase.objects.get(policy=policy, key=row["key"], version=row["v"])
        for row in newest.order_by("key")
    ]


def set_version(cases: list[EvalCase]) -> str:
    text = ",".join(f"{x.key}:{x.version}" for x in sorted(cases, key=lambda x: (x.key, x.version)))
    return hashlib.sha256(text.encode()).hexdigest()[:12]


def used(case: EvalCase) -> bool:
    return bool(EvalResult.objects.filter(case=case).exists())


# --- cases (10.1) ------------------------------------------------------------------------------


def _check_case(
    name: str, answers: dict[str, Any], expected: str, tags: list[str], note: str
) -> None:
    if not name.strip():
        raise validation_error("Give the case a name", "name")
    if not answers:
        raise validation_error("A case needs at least one answer", "answers")
    if expected not in EXPECTED:
        raise validation_error(f"Expected outcome must be one of {', '.join(EXPECTED)}", "expected")
    bad = [t for t in tags if t not in TAGS]
    if bad:
        raise validation_error(f"Unknown tag {bad[0]!r}; use {', '.join(TAGS)}", "tags")
    if len(note) > 300:
        raise validation_error("Keep the note to 300 characters", "note")


@transaction.atomic
def add_case(
    principal: Principal,
    *,
    policy_id: int,
    name: str,
    answers: dict[str, Any],
    as_of: date,
    expected: str,
    tags: list[str] | None = None,
    note: str = "",
    key: str | None = None,
    battery_type_ids: list[int] | None = None,
) -> EvalCase:
    """A new case, or the next version of `key`. The expected Outcome is required and stored
    before any run can exist for the case."""
    require_builder(principal)
    tags = sorted(set(tags or []))
    _check_case(name, answers, expected, tags, note)
    policy = _policy(policy_id)
    types = list(BatteryType.objects.filter(pk__in=battery_type_ids or [], brand=policy.brand))
    if battery_type_ids and len(types) != len(set(battery_type_ids)):
        raise validation_error(
            "A battery type does not belong to the policy's brand", "battery_types"
        )
    key = key or f"case-{uuid.uuid4().hex[:8]}"
    last = EvalCase.objects.filter(policy=policy, key=key).order_by("-version").first()
    case = EvalCase.objects.create(
        policy=policy,
        key=key,
        version=(last.version + 1) if last else 1,
        name=name.strip(),
        answers=answers,
        as_of=as_of,
        expected=expected,
        tags=tags,
        note=note,
    )
    case.battery_types.set(types)
    _audit(principal, "eval.case_add", str(case.pk), None, {
        "key": case.key, "version": case.version, "expected": expected, "tags": tags,
    })  # fmt: skip
    return cast(EvalCase, case)


@transaction.atomic
def update_case(principal: Principal, case_id: int, **changes: Any) -> EvalCase:
    """Edit a case no run has used. Once used, only a new version may change it."""
    require_builder(principal)
    case = EvalCase.objects.select_for_update().filter(pk=case_id).first()
    if case is None:
        raise validation_error("Case does not exist")
    if used(case):
        raise validation_error(
            "This case was used by a run; add a new version of it instead", "case"
        )
    before = {"expected": case.expected, "answers": case.answers}
    for field in ("name", "answers", "as_of", "expected", "tags", "note"):
        if field in changes and changes[field] is not None:
            setattr(case, field, changes[field])
    case.tags = sorted(set(case.tags))
    _check_case(case.name, dict(case.answers), case.expected, list(case.tags), case.note)
    case.save()
    _audit(principal, "eval.case_update", str(case.pk), before, {
        "expected": case.expected, "answers": case.answers,
    })  # fmt: skip
    return cast(EvalCase, case)


VOLTAGE_SEED = (
    ("voltage-12v", "12 V is inside the failing range", "12", "reject", ["boundary"],
     "Expected fixed before any run; the range edge decides it."),
    ("voltage-14-05v", "14.05 V sits between two ranges", "14.05", "escalate",
     ["boundary", "uncertain_expect_escalation"], "A gap the policy does not decide: escalate."),
)  # fmt: skip


def seed(principal: Principal, policy_id: int, as_of: date | None = None) -> list[EvalCase]:
    """The shipped voltage example. Running it twice adds nothing."""
    require_builder(principal)
    out: list[EvalCase] = []
    for key, name, volts, expected, tags, note in VOLTAGE_SEED:
        existing = EvalCase.objects.filter(policy_id=policy_id, key=key).first()
        out.append(
            existing
            or add_case(
                principal,
                policy_id=policy_id,
                key=key,
                name=name,
                answers={"Voltage": volts},
                as_of=as_of or date(2026, 1, 1),
                expected=expected,
                tags=tags,
                note=note,
            )
        )
    return out


def list_text(principal: Principal, policy_id: int) -> str:
    require_builder(principal)
    policy = _policy(policy_id)
    cases = latest_cases(policy)
    lines = [
        f"{x.key} v{x.version}  {x.expected:<8}  [{', '.join(x.tags)}]  {x.name}" for x in cases
    ]
    tags = {t: sum(1 for x in cases if t in x.tags) for t in TAGS}
    lines.append("")
    lines.append("tags: " + ", ".join(f"{t}={n}" for t, n in tags.items()))
    lines.append(f"total: {len(cases)}")
    if len(cases) < c.MIN_CASES:
        lines.append(c.SM1_NOTE)
    return "\n".join(lines)


# --- engine runs (10.2) ------------------------------------------------------------------------


def _check_rule_set(raw: dict[str, Any]) -> RuleSet:
    rule_set = logic.load(raw)
    try:
        validate_rule_set(rule_set)
    except RuleSetInvalid as exc:
        raise validation_error(f"The rule set is invalid: {exc}") from None
    return rule_set


def store_results(run: EvalRun, rule_set: RuleSet, cases: list[EvalCase]) -> dict[str, Any]:
    scored = []
    for case, s, detail in run_all(rule_set, cases):
        scored.append(s)
        EvalResult.objects.create(
            run=run, case=case, actual=s.actual, classification=s.classification, detail=detail
        )
    report = c.build_report(scored)
    run.report = report
    run.status = EvalRunStatus.SUCCEEDED
    run.finished_at = timezone.now()
    run.save(update_fields=["report", "status", "finished_at"])
    return report


def default_version(policy: Policy) -> PolicyVersion:
    coverage = (
        PolicyCoverage.objects.filter(version__policy=policy).select_related("version").first()
    )
    if coverage is None:
        raise validation_error("The policy has no active version; pass --version")
    return cast(PolicyVersion, coverage.version)


@transaction.atomic
def run_engine(principal: Principal, version_id: int) -> EvalRun:
    """Score a Policy Version with the engine. An invalid Rule Set stops here with the typed
    error and nothing is stored."""
    require_builder(principal)
    version = PolicyVersion.objects.select_related("policy").filter(pk=version_id).first()
    if version is None:
        raise validation_error("Policy version does not exist", "version")
    rule_set = _check_rule_set(version.rule_set)
    cases = latest_cases(version.policy)
    if not cases:
        raise validation_error("The policy has no evaluation cases")
    run = EvalRun.objects.create(
        run_type=EvalRunType.ENGINE,
        policy=version.policy,
        policy_version=version,
        engine_version=ENGINE_VERSION,
        set_version=set_version(cases),
        config={"policy_version_id": version.pk},
    )
    store_results(run, rule_set, cases)
    _audit(principal, "eval.run_engine", str(run.pk), None, {"version": version.pk})
    return cast(EvalRun, run)


def render_run(run: EvalRun) -> str:
    head = (
        f"run {run.pk}  type {run.run_type}  status {run.status}  engine {run.engine_version}  "
        f"set {run.set_version}"
    )
    parts = [head]
    if run.status == EvalRunStatus.FAILED:
        parts.append(f"failed: {run.failure_reason}")
        return "\n".join(parts)
    parts.append(c.render(run.report, "report"))
    if run.run_type == EvalRunType.PIPELINE:
        stats = run.draft_stats
        parts.append(
            f"draft: validated={stats.get('validated')}  items={stats.get('items')}  "
            f"flags={stats.get('flags')}  linked to a real clause={stats.get('linked')}"
        )
        baseline = run.config.get("baseline")
        if baseline:
            parts.append(
                "baseline (hand-written, engine run, information only): "
                f"correct {baseline['counts']['correct']} of {baseline['total']}, "
                f"wrongly approved {baseline['counts']['wrongly_approved']}"
            )
        parts.append(
            "config: "
            + ", ".join(f"{k}={v}" for k, v in sorted(_flat(run.config)) if k != "baseline")
        )
    return "\n".join(parts)


def _flat(config: dict[str, Any]) -> list[tuple[str, Any]]:
    return [(k, v) for k, v in config.items()]


def gate(run: EvalRun) -> list[str]:
    return c.gate_failures(run.report) if run.status == EvalRunStatus.SUCCEEDED else []


# --- compare (10.4) ----------------------------------------------------------------------------


def compare(principal: Principal, a_id: int, b_id: int, *, summary: bool = False) -> str:
    require_builder(principal)
    a = EvalRun.objects.filter(pk=a_id).first()
    b = EvalRun.objects.filter(pk=b_id).first()
    if a is None or b is None:
        raise validation_error("Run does not exist")
    if a.run_type != b.run_type:
        raise validation_error(
            f"Runs {a.pk} ({a.run_type}) and {b.pk} ({b.run_type}) have different types; "
            "engine and pipeline runs are never compared with each other"
        )
    if EvalRunStatus.SUCCEEDED not in (a.status, b.status) or a.status != b.status:
        raise validation_error("Both runs must have finished successfully")
    ra = {r.case_id: r for r in a.results.select_related("case")}
    rb = {r.case_id: r for r in b.results.select_related("case")}
    common = sorted(set(ra) & set(rb), key=lambda i: (ra[i].case.key, ra[i].case.version))
    left_out = (len(ra) - len(common)) + (len(rb) - len(common))
    changed = [(ra[i], rb[i]) for i in common if ra[i].classification != rb[i].classification]
    if summary:
        return _summary(a, b, common, changed, left_out, ra, rb)
    lines = [f"compare run {a.pk} with run {b.pk} ({a.run_type})"]
    diffs = _config_diff(a.config, b.config)
    lines.append("configuration differences: " + ("; ".join(diffs) if diffs else "none"))
    if a.set_version != b.set_version:
        lines.append(
            f"Evaluation Set versions differ ({a.set_version} vs {b.set_version}): compared "
            f"{len(common)} case(s) present in both, left out {left_out}"
        )
    lines.append(f"{'':<18}{'run ' + str(a.pk):>10}{'run ' + str(b.pk):>10}")
    for cls in c.CLASSES:
        na = sum(1 for i in common if ra[i].classification == cls)
        nb = sum(1 for i in common if rb[i].classification == cls)
        lines.append(f"{cls:<18}{na:>10}{nb:>10}")
    lines.append(f"cases whose classification changed: {len(changed)}")
    for x, y in changed:
        flag = "  !! BECAME WRONGLY APPROVED" if y.classification == c.WRONGLY_APPROVED else ""
        lines.append(
            f"  {x.case.key} v{x.case.version}: expected {x.case.expected}; "
            f"run {a.pk}: {x.actual} ({x.classification}); run {b.pk}: {y.actual} "
            f"({y.classification}){flag}"
        )
    return "\n".join(lines)


def _config_diff(a: dict[str, Any], b: dict[str, Any]) -> list[str]:
    keys = sorted((set(a) | set(b)) - {"baseline"})
    return [f"{k}: {a.get(k)!r} -> {b.get(k)!r}" for k in keys if a.get(k) != b.get(k)]


def _summary(
    a: EvalRun, b: EvalRun, common: list[int], changed: list[Any], left_out: int,
    ra: dict[int, EvalResult], rb: dict[int, EvalResult],
) -> str:  # fmt: skip
    if a.run_type != EvalRunType.PIPELINE:
        raise validation_error("--summary compares pipeline runs")
    diffs = [
        d
        for d in _config_diff(a.config, b.config)
        if not d.startswith(("mode:", "embedding_model:"))
    ]
    mode_a, mode_b = a.config.get("mode"), b.config.get("mode")
    lines = [
        f"## Drafting: {mode_a} vs {mode_b}",
        "",
        f"Evaluation Set: {len(common)} case(s) in both runs"
        + (f" ({left_out} left out)" if left_out else "")
        + ".",
    ]
    if diffs:
        lines += ["", "The runs also differ in: " + "; ".join(diffs) + "."]
    lines += [
        "",
        f"| classification | {mode_a} (run {a.pk}) | {mode_b} (run {b.pk}) |",
        "|---|---|---|",
    ]
    for cls in c.CLASSES:
        na = sum(1 for i in common if ra[i].classification == cls)
        nb = sum(1 for i in common if rb[i].classification == cls)
        lines.append(f"| {cls} | {na} | {nb} |")
    lines += ["", f"Cases that changed: {len(changed)}."]
    for x, y in changed:
        lines.append(f"- {x.case.key}: {x.classification} -> {y.classification}")
    lines += [
        "",
        "The numbers are a self-graded smoke test on invented cases; they support no wider claim.",
    ]
    return "\n".join(lines)


def save_markdown(text: str, a_id: int, b_id: int) -> Path:
    """Write under `documents/`, never over an existing file."""
    folder = Path(settings.BASE_DIR).parent / "documents"
    folder.mkdir(exist_ok=True)
    path = folder / f"eval-compare-{a_id}-vs-{b_id}.md"
    try:
        with path.open("x", encoding="utf-8") as handle:
            handle.write(text + "\n")
    except FileExistsError:
        raise validation_error(f"{path.name} already exists; it was not overwritten") from None
    return path


__all__ = ["BUILDER", "CommandError"]
