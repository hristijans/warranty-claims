"""Range findings: gaps and overlaps in how Rules cover a numeric Fact's valid range.

Coverage is computed over elementary pieces of the number line (open stretches between
breakpoints, and the breakpoints themselves), so open and closed ends are exact and no
arithmetic beyond comparison is needed.
"""

from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from hashlib import sha256
from typing import Literal

from engine.canonical import canonical_bytes
from engine.intervals import Interval
from engine.numbers import canonical_decimal
from engine.schema import (
    And,
    Comparison,
    Condition,
    Fact,
    FactType,
    Includes,
    InRange,
    Not,
    NumberValue,
    OneOf,
    Or,
    RuleSet,
)
from engine.validation import condition_fact_ids


@dataclass(frozen=True)
class Piece:
    """A single point (lo == hi) or the open stretch between two breakpoints (None = unbounded)."""

    lo: Decimal | None
    hi: Decimal | None
    point: bool = False


Covers = Callable[[Piece], bool]


@dataclass(frozen=True)
class Finding:
    finding_id: str
    kind: Literal["gap", "overlap"]
    fact_id: str
    interval: Interval
    # Overlap: Rules sharing the stretch. Gap: Rules compared (same other terms).
    rule_ids: tuple[str, ...]


@dataclass(frozen=True)
class Coverage:
    """A stretch of the valid range covered by exactly these Rules (none = a gap)."""

    interval: Interval
    rule_ids: tuple[str, ...]


def covers(interval: Interval, piece: Piece) -> bool:
    if piece.point:
        assert piece.lo is not None
        return interval.contains(piece.lo)
    if interval.lower is not None and (piece.lo is None or interval.lower > piece.lo):
        return False
    return not (interval.upper is not None and (piece.hi is None or interval.upper < piece.hi))


class _Unanalyzable(Exception):
    """The condition mixes the Fact with other Facts in a way that cannot be separated."""


def _comparison_covers(term: Comparison) -> Covers:
    assert isinstance(term.value, NumberValue)
    v = term.value.value
    closed = Interval(lower=v, upper=v, lower_closed=True, upper_closed=True)
    match term.op:
        case "eq":
            return lambda p: covers(closed, p)
        case "ne":
            return lambda p: not covers(closed, p)
        case "lt":
            below = Interval(lower=None, upper=v, lower_closed=False, upper_closed=False)
        case "le":
            below = Interval(lower=None, upper=v, lower_closed=False, upper_closed=True)
        case "gt":
            below = Interval(lower=v, upper=None, lower_closed=False, upper_closed=False)
        case "ge":
            below = Interval(lower=v, upper=None, lower_closed=True, upper_closed=False)
    return lambda p: covers(below, p)


def _bounds(condition: Condition, fact_id: str, into: set[Decimal]) -> None:
    match condition:
        case Comparison() if condition.fact_id == fact_id and isinstance(
            condition.value, NumberValue
        ):
            into.add(condition.value.value)
        case InRange() if condition.fact_id == fact_id:
            for end in (condition.interval.lower, condition.interval.upper):
                if end is not None:
                    into.add(end)
        case And() | Or():
            for operand in condition.operands:
                _bounds(operand, fact_id, into)
        case Not():
            _bounds(condition.operand, fact_id, into)


def _key(condition: Condition) -> str:
    """Order-independent text for a condition: nested And/Or are flattened and sorted."""
    match condition:
        case And() | Or():
            kind = condition.kind
            parts: list[str] = []
            for operand in condition.operands:
                if operand.kind == kind:
                    parts.append(_key(operand)[len(kind) + 1 : -1])
                else:
                    parts.append(_key(operand))
            return f"{kind}(" + "\x1f".join(sorted(parts)) + ")"
        case Not():
            return f"not({_key(condition.operand)})"
        case _:
            return canonical_bytes(condition).decode()


def _split(condition: Condition, fact_id: str) -> tuple[Covers | None, str]:
    """The rule's coverage of the Fact (None: no condition on it) and a key for the rest."""
    ids = condition_fact_ids(condition)
    if fact_id not in ids:
        return None, _key(condition)
    if ids != {fact_id}:
        return _split_mixed(condition, fact_id)
    return _only_fact(condition), ""


def _only_fact(condition: Condition) -> Covers:
    match condition:
        case InRange():
            interval = condition.interval
            return lambda p: covers(interval, p)
        case Comparison():
            if not isinstance(condition.value, NumberValue):
                raise _Unanalyzable
            return _comparison_covers(condition)
        case And():
            parts = [_only_fact(o) for o in condition.operands]
            return lambda p: all(c(p) for c in parts)
        case Or():
            parts = [_only_fact(o) for o in condition.operands]
            return lambda p: any(c(p) for c in parts)
        case Not():
            inner = _only_fact(condition.operand)
            return lambda p: not inner(p)
        case OneOf() | Includes():
            raise _Unanalyzable
    raise AssertionError("unreachable")


def _split_mixed(condition: Condition, fact_id: str) -> tuple[Covers | None, str]:
    if not isinstance(condition, And):
        raise _Unanalyzable
    parts: list[Covers] = []
    rest: list[str] = []
    for operand in _flatten_and(condition):
        ids = condition_fact_ids(operand)
        if fact_id not in ids:
            rest.append(_key(operand))
        elif ids == {fact_id}:
            parts.append(_only_fact(operand))
        else:
            raise _Unanalyzable
    return (lambda p: all(c(p) for c in parts)), "\x1f".join(sorted(rest))


def _flatten_and(condition: And) -> list[Condition]:
    flat: list[Condition] = []
    for operand in condition.operands:
        if isinstance(operand, And):
            flat.extend(_flatten_and(operand))
        else:
            flat.append(operand)
    return flat


def _pieces(points: list[Decimal]) -> list[Piece]:
    pieces: list[Piece] = [Piece(None, points[0])]
    for i, p in enumerate(points):
        pieces.append(Piece(p, p, point=True))
        pieces.append(Piece(p, points[i + 1] if i + 1 < len(points) else None))
    return pieces


def _interval(first: Piece, last: Piece) -> Interval:
    """The interval spanned from the start of `first` to the end of `last`."""
    lower = first.lo
    upper = last.hi
    lower_closed = first.point and lower is not None
    upper_closed = last.point and upper is not None
    return Interval(lower=lower, upper=upper, lower_closed=lower_closed, upper_closed=upper_closed)


def coverage(
    valid_range: Interval, members: list[tuple[str, Covers]], points: set[Decimal]
) -> list[Coverage]:
    """Partition the valid range into maximal stretches with the same covering Rules."""
    ordered = sorted(points | {b for b in (valid_range.lower, valid_range.upper) if b is not None})
    if not ordered:
        return [Coverage(valid_range, tuple(rid for rid, _ in members))]
    runs: list[tuple[Piece, Piece, tuple[str, ...]]] = []
    for piece in _pieces(ordered):
        if not covers(valid_range, piece):
            continue
        who = tuple(rid for rid, c in members if c(piece))
        if runs and runs[-1][2] == who:
            runs[-1] = (runs[-1][0], piece, who)
        else:
            runs.append((piece, piece, who))
    return [Coverage(_interval(first, last), who) for first, last, who in runs]


def _finding_id(
    kind: str, fact_id: str, rest: str, interval: Interval, rules: tuple[str, ...]
) -> str:
    def end(value: Decimal | None) -> str:
        return "inf" if value is None else canonical_decimal(value)

    text = "|".join(
        [
            kind,
            fact_id,
            rest,
            end(interval.lower),
            "[" if interval.lower_closed else "(",
            end(interval.upper),
            "]" if interval.upper_closed else ")",
            ",".join(rules) if kind == "overlap" else "",
        ]
    )
    return sha256(text.encode()).hexdigest()[:16]


def _group(
    rule_set: RuleSet, fact: Fact
) -> tuple[dict[str, list[tuple[str, Covers]]], set[Decimal], bool]:
    """Groups, breakpoints, and whether a Rule touching the Fact could not be analyzed."""
    groups: dict[str, list[tuple[str, Covers]]] = {}
    points: set[Decimal] = set()
    skipped = False
    for rule in rule_set.rules:
        try:
            cover, rest = _split(rule.condition, fact.id)
        except _Unanalyzable:
            skipped = True
            continue
        if cover is None:
            continue
        _bounds(rule.condition, fact.id, points)
        groups.setdefault(rest, []).append((rule.id, cover))
    return groups, points, skipped


@dataclass(frozen=True)
class RangeAnalysis:
    findings: list[Finding]
    # Numeric Facts where a Rule could not be analysed, so gaps may be hidden for them.
    not_fully_analyzed: tuple[str, ...]


def find_range_findings(rule_set: RuleSet) -> list[Finding]:
    return analyze_ranges(rule_set).findings


def analyze_ranges(rule_set: RuleSet) -> RangeAnalysis:
    findings: list[Finding] = []
    partial: list[str] = []
    for fact in rule_set.facts:
        if fact.type is not FactType.NUMBER or fact.valid_range is None:
            continue
        groups, points, skipped = _group(rule_set, fact)
        if skipped:
            partial.append(fact.id)
        for rest in sorted(groups):
            members = groups[rest]
            if len(members) < 2:
                continue
            for stretch in coverage(fact.valid_range, members, points):
                if len(stretch.rule_ids) == 1:
                    continue
                kind: Literal["gap", "overlap"] = "gap" if not stretch.rule_ids else "overlap"
                if kind == "gap" and skipped:
                    continue  # an unanalyzed Rule may cover it: never report a possibly false gap
                rules = tuple(sorted(stretch.rule_ids))
                involved = rules if kind == "overlap" else tuple(sorted(rid for rid, _ in members))
                findings.append(
                    Finding(
                        _finding_id(kind, fact.id, rest, stretch.interval, rules),
                        kind,
                        fact.id,
                        stretch.interval,
                        involved,
                    )
                )
    return RangeAnalysis(findings, tuple(partial))


__all__ = ["Finding", "RangeAnalysis", "analyze_ranges", "find_range_findings"]
