import inspect
from collections.abc import Callable
from decimal import Decimal
from functools import partial

from hypothesis import given, settings
from hypothesis import strategies as st

from engine import Fact, FactType, Interval, Rule, RuleSet, analyze_ranges, find_range_findings
from engine import findings as findings_module
from engine.findings import Piece, coverage, covers
from engine.schema import And, Comparison, InRange, Not, NumberValue, Or

D = Decimal
SRC = {"document_id": "1", "char_start": 0, "char_end": 5}


def iv(lo: str | None, hi: str | None, lc: bool = True, uc: bool = True) -> Interval:
    return Interval(
        lower=None if lo is None else D(lo),
        upper=None if hi is None else D(hi),
        lower_closed=lc and lo is not None,
        upper_closed=uc and hi is not None,
    )


def fact(fid: str, lo: str, hi: str) -> Fact:
    return Fact(id=fid, name=fid, type=FactType.NUMBER, valid_range=iv(lo, hi))


def rule(rid: str, condition: object) -> Rule:
    return Rule.model_validate(
        {
            "id": rid,
            "condition": condition,
            "outcome": "reject",
            "priority": 0,
            "source_clause": SRC,
        }
    )


def rng(fid: str, interval: Interval) -> InRange:
    return InRange(fact_id=fid, interval=interval)


def grp(*terms: object) -> And:
    return And(operands=tuple(terms))  # type: ignore[arg-type]


def ruleset(facts: list[Fact], rules: list[Rule]) -> RuleSet:
    return RuleSet(facts=tuple(facts), rules=tuple(rules))


def kinds(rs: RuleSet) -> list[tuple[str, str]]:
    return [(f.kind, _text(f.interval)) for f in find_range_findings(rs)]


def _text(i: Interval) -> str:
    lo = "-inf" if i.lower is None else str(i.lower)
    hi = "inf" if i.upper is None else str(i.upper)
    return f"{'[' if i.lower_closed else '('}{lo}, {hi}{']' if i.upper_closed else ')'}"


def test_spec_example_gap_between_contiguous_bands() -> None:
    rs = ruleset(
        [fact("sg", "1.20", "1.28"), fact("v", "11.00", "12.00")],
        [
            rule("a", grp(rng("sg", iv("1.20", "1.25", True, False)))),
            rule("b", grp(rng("sg", iv("1.25", "1.28")))),
            rule("c", grp(rng("v", iv("11.00", "11.70")))),
            rule("d", grp(rng("v", iv("11.71", "12.00")))),
        ],
    )
    found = find_range_findings(rs)
    assert [(f.fact_id, f.kind, _text(f.interval)) for f in found] == [
        ("v", "gap", "(11.70, 11.71)")
    ]
    assert any(i.contains(D("11.705")) for i in [found[0].interval])


def test_shared_closed_boundary_is_an_overlap_of_exactly_one_point() -> None:
    rs = ruleset(
        [fact("sg", "1.20", "1.28")],
        [
            rule("a", grp(rng("sg", iv("1.20", "1.25")))),
            rule("b", grp(rng("sg", iv("1.25", "1.28")))),
        ],
    )
    found = find_range_findings(rs)
    assert [(f.kind, _text(f.interval), f.rule_ids) for f in found] == [
        ("overlap", "[1.25, 1.25]", ("a", "b"))
    ]


def test_both_open_at_a_shared_boundary_leaves_a_point_gap() -> None:
    rs = ruleset(
        [fact("x", "0", "10")],
        [
            rule("a", grp(rng("x", iv("0", "5", True, False)))),
            rule("b", grp(rng("x", iv("5", "10", False, True)))),
        ],
    )
    assert kinds(rs) == [("gap", "[5, 5]")]


def test_open_closed_pairs_at_a_boundary_are_clean() -> None:
    for a_closed, b_closed in [(False, True), (True, False)]:
        rs = ruleset(
            [fact("x", "0", "10")],
            [
                rule("a", grp(rng("x", iv("0", "5", True, a_closed)))),
                rule("b", grp(rng("x", iv("5", "10", b_closed, True)))),
            ],
        )
        assert kinds(rs) == []


def test_unbounded_ends_and_clipping_to_the_valid_range() -> None:
    rs = ruleset(
        [fact("x", "0", "10")],
        [rule("a", grp(rng("x", iv(None, "4")))), rule("b", grp(rng("x", iv("6", "99"))))],
    )
    assert kinds(rs) == [("gap", "(4, 6)")]


def test_or_terms_give_two_intervals_and_not_complements() -> None:
    rs = ruleset(
        [fact("x", "0", "10")],
        [
            rule("a", Or(operands=(rng("x", iv("0", "2")), rng("x", iv("8", "10"))))),
            rule("b", Not(operand=rng("x", iv("2", "8", False, False)))),
        ],
    )
    # b covers [0,2] and [8,10]; both rules cover exactly the same stretches
    assert kinds(rs) == [("overlap", "[0, 2]"), ("gap", "(2, 8)"), ("overlap", "[8, 10]")]


def test_comparisons_participate() -> None:
    rs = ruleset(
        [fact("x", "0", "10")],
        [
            rule("a", Comparison(fact_id="x", op="lt", value=NumberValue(value=D("5")))),
            rule("b", Comparison(fact_id="x", op="gt", value=NumberValue(value=D("5")))),
        ],
    )
    assert kinds(rs) == [("gap", "[5, 5]")]


def test_rules_are_compared_only_when_the_rest_of_the_condition_matches() -> None:
    other = Comparison(fact_id="y", op="eq", value=NumberValue(value=D("1")))
    other2 = Comparison(fact_id="y", op="eq", value=NumberValue(value=D("2")))
    facts = [fact("x", "0", "10"), fact("y", "0", "10")]
    apart = ruleset(
        facts,
        [
            rule("a", grp(rng("x", iv("0", "6")), other)),
            rule("b", grp(rng("x", iv("4", "10")), other2)),
        ],
    )
    assert [f for f in find_range_findings(apart) if f.fact_id == "x"] == []
    together = ruleset(
        facts,
        [
            rule("a", grp(rng("x", iv("0", "6")), other)),
            rule("b", grp(rng("x", iv("4", "10")), other)),
        ],
    )
    assert [
        (f.kind, _text(f.interval)) for f in find_range_findings(together) if f.fact_id == "x"
    ] == [("overlap", "[4, 6]")]


def test_a_catch_all_rule_never_covers_or_hides_a_gap() -> None:
    rs = ruleset(
        [fact("x", "0", "10"), fact("y", "0", "10")],
        [
            rule("a", grp(rng("x", iv("0", "4")))),
            rule("b", grp(rng("x", iv("6", "10")))),
            rule("catch", grp(Comparison(fact_id="y", op="gt", value=NumberValue(value=D("1"))))),
        ],
    )
    assert kinds(rs) == [("gap", "(4, 6)")]


def test_no_findings_for_exact_cover_single_rule_empty_or_no_numeric_terms() -> None:
    exact = ruleset(
        [fact("x", "0", "10")],
        [
            rule("a", grp(rng("x", iv("0", "5", True, False)))),
            rule("b", grp(rng("x", iv("5", "10")))),
        ],
    )
    assert find_range_findings(exact) == []
    single = ruleset([fact("x", "0", "10")], [rule("a", grp(rng("x", iv("0", "3"))))])
    assert find_range_findings(single) == []
    assert find_range_findings(RuleSet()) == []
    assert find_range_findings(ruleset([fact("x", "0", "10")], [])) == []


def test_finding_ids_are_stable_when_unrelated_rules_change() -> None:
    base = [rule("a", grp(rng("x", iv("0", "4")))), rule("b", grp(rng("x", iv("6", "10"))))]
    first = find_range_findings(ruleset([fact("x", "0", "10"), fact("z", "0", "1")], base))
    extra = base + [rule("c", grp(rng("z", iv("0", "1"))))]
    second = find_range_findings(ruleset([fact("x", "0", "10"), fact("z", "0", "1")], extra))
    assert [f.finding_id for f in first] == [f.finding_id for f in second]
    moved = find_range_findings(
        ruleset([fact("x", "0", "10")], [base[0], rule("b", grp(rng("x", iv("7", "10"))))])
    )
    assert moved[0].finding_id != first[0].finding_id


def test_analysis_source_never_uses_floats() -> None:
    source = inspect.getsource(findings_module)
    assert "float(" not in source


# ---- property: gap + overlap + exactly-once stretches partition the valid range ----

POINTS = [D(str(n)) for n in range(0, 9)]


@st.composite
def intervals(draw: st.DrawFn) -> Interval:
    lo = draw(st.sampled_from([None, *POINTS]))
    hi = draw(st.sampled_from([None, *POINTS]))
    if lo is not None and hi is not None and lo > hi:
        lo, hi = hi, lo
    if lo is not None and lo == hi:
        return Interval(lower=lo, upper=hi, lower_closed=True, upper_closed=True)
    return Interval(
        lower=lo,
        upper=hi,
        lower_closed=lo is not None and draw(st.booleans()),
        upper_closed=hi is not None and draw(st.booleans()),
    )


def _covered_by(interval: Interval, piece: Piece) -> bool:
    return covers(interval, piece)


SAMPLES = [D(n) / D(2) for n in range(-4, 25)]


@settings(max_examples=200, deadline=None)
@given(st.lists(intervals(), min_size=0, max_size=5), intervals())
def test_stretches_partition_the_valid_range(
    rule_intervals: list[Interval], valid: Interval
) -> None:
    members: list[tuple[str, Callable[[Piece], bool]]] = [
        (f"r{i}", partial(_covered_by, i_)) for i, i_ in enumerate(rule_intervals)
    ]
    points = {b for i in rule_intervals for b in (i.lower, i.upper) if b is not None}
    stretches = coverage(valid, members, points)
    for value in SAMPLES:
        hits = [s for s in stretches if s.interval.contains(value)]
        if valid.contains(value):
            assert len(hits) == 1, (value, stretches)
            expected = tuple(f"r{i}" for i, i_ in enumerate(rule_intervals) if i_.contains(value))
            assert hits[0].rule_ids == expected
        else:
            assert hits == []
    assert Piece(None, None) is not None


def test_gaps_are_never_reported_while_an_unanalyzable_rule_touches_the_fact() -> None:
    y = Comparison(fact_id="y", op="gt", value=NumberValue(value=D("1")))
    mixed = Or(operands=(grp(rng("x", iv("10", "20", True, False)), y), Not(operand=y)))
    facts = [fact("x", "0", "100"), fact("y", "0", "10")]
    rs = ruleset(
        facts,
        [
            rule("a", grp(rng("x", iv("0", "10", True, False)))),
            rule("b", grp(rng("x", iv("20", "100")))),
            rule("c", mixed),
        ],
    )
    assert [f for f in find_range_findings(rs) if f.kind == "gap"] == []
    assert analyze_ranges(rs).not_fully_analyzed == ("x", "y")


def test_a_fully_analysed_rule_set_reports_no_partial_facts() -> None:
    rs = ruleset(
        [fact("x", "0", "100")],
        [rule("a", grp(rng("x", iv("0", "10")))), rule("b", grp(rng("x", iv("20", "100"))))],
    )
    result = analyze_ranges(rs)
    assert result.not_fully_analyzed == ()
    assert result.findings == find_range_findings(rs)


def test_equivalent_other_terms_group_together() -> None:
    y = Comparison(fact_id="y", op="gt", value=NumberValue(value=D("1")))
    facts = [fact("x", "0", "20"), fact("y", "0", "10")]
    rs = ruleset(
        facts,
        [
            rule("a", grp(rng("x", iv("0", "10", True, False)), y)),
            rule("b", grp(rng("x", iv("10", "20", False, True)), grp(y))),
        ],
    )
    assert [(f.kind, _text(f.interval)) for f in find_range_findings(rs)] == [("gap", "[10, 10]")]


def test_leading_trailing_gaps_wholly_outside_and_lower_overhang() -> None:
    rs = ruleset(
        [fact("x", "0", "10")],
        [
            rule("a", grp(rng("x", iv("-5", "3")))),
            rule("b", grp(rng("x", iv("5", "7")))),
            rule("c", grp(rng("x", iv("50", "60")))),
        ],
    )
    assert kinds(rs) == [("gap", "(3, 5)"), ("gap", "(7, 10]")]


def test_eq_and_ne_comparisons() -> None:
    rs = ruleset(
        [fact("x", "0", "10")],
        [
            rule("a", Comparison(fact_id="x", op="eq", value=NumberValue(value=D("5")))),
            rule("b", Comparison(fact_id="x", op="ne", value=NumberValue(value=D("5")))),
        ],
    )
    assert find_range_findings(rs) == []


def test_finding_ids_ignore_rule_order_and_overlap_ids_name_the_rules() -> None:
    a = rule("a", grp(rng("x", iv("0", "6"))))
    b = rule("b", grp(rng("x", iv("4", "10"))))
    one = find_range_findings(ruleset([fact("x", "0", "10")], [a, b]))
    two = find_range_findings(ruleset([fact("x", "0", "10")], [b, a]))
    assert [f.finding_id for f in one] == [f.finding_id for f in two]
    c = rule("c", grp(rng("x", iv("4", "10"))))
    three = find_range_findings(ruleset([fact("x", "0", "10")], [a, c]))
    assert one[0].finding_id != three[0].finding_id
