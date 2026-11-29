import itertools
from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from engine import (
    And,
    BooleanValue,
    Comparison,
    Condition,
    DateValue,
    Declined,
    Fact,
    FactType,
    Includes,
    InRange,
    Interval,
    InvalidAnswer,
    Not,
    NumberValue,
    OneOf,
    Or,
    TextValue,
    Unknown,
    UntrustedFactInCondition,
    evaluate_condition,
)

D = Decimal
FACTS = {
    "n": Fact(
        id="n",
        name="N",
        type=FactType.NUMBER,
        valid_range=Interval(lower=D(0), upper=D(100), lower_closed=True, upper_closed=True),
    ),
    "b": Fact(id="b", name="B", type=FactType.BOOLEAN),
    "d": Fact(id="d", name="D", type=FactType.DATE),
    "c": Fact(id="c", name="C", type=FactType.CHOICE, options=("x", "y", "z")),
    "m": Fact(id="m", name="M", type=FactType.MULTI_CHOICE, options=("x", "y", "z")),
    "t": Fact(id="t", name="T", type=FactType.TEXT),
    "f": Fact(id="f", name="F", type=FactType.FILE),
}


def ev(cond: Condition, answers: dict[str, Any]) -> Any:
    return evaluate_condition(cond, answers, FACTS)


yes = Comparison(fact_id="b", op="eq", value=BooleanValue(value=True))


def test_yes_no_and_unanswered_is_unknown_never_false() -> None:
    assert ev(yes, {"b": True}) is True
    assert ev(yes, {"b": False}) is False
    assert ev(yes, {}) is Unknown
    assert ev(yes, {"b": Declined}) is Unknown


def test_choice_and_multi_choice() -> None:
    one = OneOf(fact_id="c", options=("x", "y"))
    assert ev(one, {"c": "y"}) is True and ev(one, {"c": "z"}) is False and ev(one, {}) is Unknown
    inc = Includes(fact_id="m", options=("x",))
    assert ev(inc, {"m": frozenset({"x", "z"})}) is True
    assert ev(inc, {"m": frozenset({"z"})}) is False
    assert ev(inc, {"m": Declined}) is Unknown


def test_ranges_honour_open_and_closed_ends() -> None:
    first = InRange(
        fact_id="n",
        interval=Interval(lower=D("12.0"), upper=D("14.0"), lower_closed=True, upper_closed=True),
    )
    second = InRange(
        fact_id="n",
        interval=Interval(lower=D("14.1"), upper=D("15.0"), lower_closed=True, upper_closed=True),
    )
    assert (ev(first, {"n": D("14.05")}), ev(second, {"n": D("14.05")})) == (False, False)
    assert (ev(first, {"n": D("14.0")}), ev(second, {"n": D("14.0")})) == (True, False)
    opened = InRange(
        fact_id="n",
        interval=Interval(lower=D(10), upper=D(20), lower_closed=False, upper_closed=False),
    )
    assert (
        ev(opened, {"n": D(10)}) is False
        and ev(opened, {"n": D(20)}) is False
        and ev(opened, {"n": D(15)}) is True
    )


@pytest.mark.parametrize(
    ("op", "expected"),
    [("eq", False), ("ne", True), ("lt", True), ("le", True), ("gt", False), ("ge", False)],
)
def test_number_and_date_comparisons(op: Any, expected: bool) -> None:
    assert (
        ev(Comparison(fact_id="n", op=op, value=NumberValue(value=D(50))), {"n": D(40)}) is expected
    )
    assert (
        ev(
            Comparison(fact_id="d", op=op, value=DateValue(value=date(2025, 6, 1))),
            {"d": date(2025, 1, 1)},
        )
        is expected
    )


def test_invalid_answers_raise_naming_the_fact() -> None:
    cond = Comparison(fact_id="n", op="gt", value=NumberValue(value=D(1)))
    for bad in (1.5, True, "5", D(101), D(-1)):
        with pytest.raises(InvalidAnswer) as caught:
            ev(cond, {"n": bad})
        assert caught.value.fact_id == "n"
    with pytest.raises(InvalidAnswer):
        ev(OneOf(fact_id="c", options=("x",)), {"c": "nope"})
    with pytest.raises(InvalidAnswer):
        ev(yes, {"b": "yes"})


def test_free_text_and_file_facts_are_refused() -> None:
    for fid in ("t", "f"):
        with pytest.raises(UntrustedFactInCondition):
            ev(Comparison(fact_id=fid, op="eq", value=TextValue(value="x")), {})
    with pytest.raises(UntrustedFactInCondition):
        evaluate_condition(
            Comparison(fact_id="zz", op="eq", value=TextValue(value="x")), {"zz": "x"}
        )


TRUTHS = [True, False, Unknown]


def _and_or(values: list[Any], kind: type) -> Any:
    answers: dict[str, Any] = {}
    operands = []
    for i, v in enumerate(values):
        fid = f"b{i}"
        operands.append(Comparison(fact_id=fid, op="eq", value=BooleanValue(value=True)))
        if v is not Unknown:
            answers[fid] = v
    return evaluate_condition(kind(operands=tuple(operands)), answers)


def test_and_or_not_truth_tables() -> None:
    for a, b in itertools.product(TRUTHS, repeat=2):
        expected_and = (
            False if (a is False or b is False) else (Unknown if Unknown in (a, b) else True)
        )
        expected_or = (
            True if (a is True or b is True) else (Unknown if Unknown in (a, b) else False)
        )
        assert _and_or([a, b], And) is expected_and
        assert _and_or([a, b], Or) is expected_or
    assert evaluate_condition(Not(operand=yes), {"b": True}) is False
    assert evaluate_condition(Not(operand=yes), {"b": False}) is True
    assert evaluate_condition(Not(operand=yes), {}) is Unknown
    assert _and_or([False, Unknown], And) is False
    assert _and_or([True, Unknown], Or) is True
    assert _and_or([True, Unknown], And) is Unknown


bools = st.sampled_from(["p", "q", "r"])
terms = st.builds(lambda f: Comparison(fact_id=f, op="eq", value=BooleanValue(value=True)), bools)
conditions = st.recursive(
    terms,
    lambda inner: st.one_of(
        st.builds(lambda xs: And(operands=tuple(xs)), st.lists(inner, min_size=1, max_size=3)),
        st.builds(lambda xs: Or(operands=tuple(xs)), st.lists(inner, min_size=1, max_size=3)),
        st.builds(lambda x: Not(operand=x), inner),
    ),
    max_leaves=8,
)
answer_sets = st.dictionaries(bools, st.booleans())


@given(conditions, answer_sets, st.sets(bools))
def test_declining_answers_never_flips_a_determined_result(
    cond: Condition, answers: dict[str, bool], declined: set[str]
) -> None:
    before = evaluate_condition(cond, answers)
    after = evaluate_condition(cond, {**answers, **dict.fromkeys(declined, Declined)})
    assert after is before or after is Unknown


@given(conditions, answer_sets)
def test_answer_order_does_not_matter(cond: Condition, answers: dict[str, bool]) -> None:
    reordered = dict(reversed(list(answers.items())))
    assert evaluate_condition(cond, answers) is evaluate_condition(cond, reordered)
