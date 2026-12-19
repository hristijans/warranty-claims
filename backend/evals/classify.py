"""How one result is judged. Pure: no database, no clock."""

from collections import Counter
from dataclasses import dataclass
from typing import Any

WRONGLY_APPROVED = "wrongly_approved"
WRONGLY_REJECTED = "wrongly_rejected"
ESCALATED = "escalated"
CORRECT = "correct"
WRONG = "wrong"
CLASSES = (CORRECT, ESCALATED, WRONG, WRONGLY_APPROVED, WRONGLY_REJECTED)

APPROVING = ("replace", "repair")
UNCERTAIN = "uncertain_expect_escalation"
BOUNDARY = "boundary"
TARGET_PERCENT = 90
MIN_CASES = 30
SM1_NOTE = "SM-1 needs at least 30 cases per policy."
SMOKE_NOTE = "Self-graded smoke test, not proof."


def classify(expected: str, actual: str, tags: list[str]) -> str:
    """The first matching class. A case tagged `uncertain_expect_escalation` is correct only when
    the result is an Escalation, whatever its stored Outcome says."""
    if UNCERTAIN in tags:
        if actual == "escalate":
            return CORRECT
        expected = "escalate"
    if actual in APPROVING and expected in ("reject", "escalate"):
        return WRONGLY_APPROVED
    if actual == "reject" and expected in APPROVING:
        return WRONGLY_REJECTED
    if (actual == "escalate") != (expected == "escalate") and actual != "incomplete":
        return ESCALATED
    return CORRECT if actual == expected else WRONG


@dataclass(frozen=True)
class Scored:
    key: str
    version: int
    tags: tuple[str, ...]
    expected: str
    actual: str
    classification: str
    no_clause: bool = False


def build_report(scored: list[Scored]) -> dict[str, Any]:
    """Counts only; the escalation rate is information and never a verdict."""
    total = len(scored)
    counts = Counter(s.classification for s in scored)
    boundary = Counter(s.classification for s in scored if BOUNDARY in s.tags)
    escalations = sum(1 for s in scored if s.actual == "escalate")
    correct = counts[CORRECT]
    return {
        "total": total,
        "counts": {c: counts[c] for c in CLASSES},
        "boundary": {"total": sum(boundary.values()), **{c: boundary[c] for c in CLASSES}},
        "escalation_rate": round(escalations / total, 4) if total else 0.0,
        "correct_percent": round(100 * correct / total, 1) if total else 0.0,
        "approved_without_clause": sum(1 for s in scored if s.no_clause),
        "target_percent": TARGET_PERCENT,
        "meets_minimum": total >= MIN_CASES,
    }


def gate_failures(report: dict[str, Any]) -> list[str]:
    """What fails CI. A high escalation rate never does, and a low one is never success."""
    failures = []
    if report["counts"][WRONGLY_APPROVED]:
        failures.append(f"{report['counts'][WRONGLY_APPROVED]} wrongly approved case(s)")
    if report["approved_without_clause"]:
        failures.append(
            f"{report['approved_without_clause']} approval(s) without a supporting clause"
        )
    return failures


def render(report: dict[str, Any], title: str) -> str:
    c, b = report["counts"], report["boundary"]
    lines = [
        title,
        f"cases: {report['total']}",
        f"correct: {c[CORRECT]}  escalated: {c[ESCALATED]}  wrong: {c[WRONG]}  "
        f"wrongly approved: {c[WRONGLY_APPROVED]}  wrongly rejected: {c[WRONGLY_REJECTED]}",
        f"boundary cases: {b['total']}  correct: {b[CORRECT]}  escalated: {b[ESCALATED]}  "
        f"wrong: {b[WRONG]}  wrongly approved: {b[WRONGLY_APPROVED]}  "
        f"wrongly rejected: {b[WRONGLY_REJECTED]}",
        f"escalation rate: {report['escalation_rate']:.1%} (information only)",
    ]
    if report["meets_minimum"]:
        lines.append(
            f"correct: {report['correct_percent']}% against a {report['target_percent']}% target. "
            f"{SMOKE_NOTE}"
        )
    else:
        lines.append(f"correct: {report['correct_percent']}%. {SM1_NOTE} {SMOKE_NOTE}")
    return "\n".join(lines)
