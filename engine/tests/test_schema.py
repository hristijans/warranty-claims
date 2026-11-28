import json
from datetime import date
from decimal import Decimal

import pytest
from pydantic import ValidationError

from engine import (
    RULESET_SCHEMA_VERSION,
    And,
    BooleanValue,
    Comparison,
    DateValue,
    Fact,
    FactType,
    Includes,
    InRange,
    Interval,
    Not,
    NumberValue,
    OneOf,
    Or,
    Outcome,
    Question,
    Rule,
    RuleSet,
    RuleSetInvalid,
    SourceClause,
    TextValue,
    ViolationCode,
    canonical_bytes,
    canonical_decimal,
    content_hash,
    validate_rule_set,
)
from engine.version import ENGINE_VERSION


def iv(lo: str | None, hi: str | None, lc: bool, uc: bool) -> Interval:
    return Interval(lower=lo, upper=hi, lower_closed=lc, upper_closed=uc)  # type: ignore[arg-type]


CLAUSE = SourceClause(document_id="d1", char_start=0, char_end=10)


def rule(rid: str = "r1", fact: str = "volts", priority: int = 1) -> Rule:
    return Rule(
        id=rid,
        condition=InRange(fact_id=fact, interval=iv("12", "14", True, True)),
        outcome=Outcome.REPLACE,
        priority=priority,
        source_clause=CLAUSE,
    )


def valid_set() -> RuleSet:
    return RuleSet(
        facts=(
            Fact(
                id="volts",
                name="Volts",
                type=FactType.NUMBER,
                unit="V",
                valid_range=iv("0", "20", True, True),
            ),
            Fact(id="swollen", name="Swollen", type=FactType.BOOLEAN),
            Fact(id="bought", name="Bought", type=FactType.DATE),
            Fact(id="kind", name="Kind", type=FactType.CHOICE, options=("a", "b")),
            Fact(id="tags", name="Tags", type=FactType.MULTI_CHOICE, options=("x", "y")),
            Fact(id="photo", name="Photo", type=FactType.FILE),
        ),
        questions=(
            Question(id="q1", fact_id="volts", text="Voltage?", order=1, source_clause=CLAUSE),
            Question(
                id="q2",
                fact_id="swollen",
                text="Swollen?",
                order=2,
                source_clause=CLAUSE,
                trigger=Comparison(
                    fact_id="volts", op="lt", value=NumberValue(value=Decimal("12.5"))
                ),
            ),
        ),
        rules=(
            rule(),
            Rule(
                id="r2",
                condition=And(
                    operands=(
                        Not(
                            operand=Comparison(
                                fact_id="swollen", op="eq", value=BooleanValue(value=True)
                            )
                        ),
                        Or(
                            operands=(
                                Comparison(
                                    fact_id="bought",
                                    op="ge",
                                    value=DateValue(value=date(2026, 1, 1)),
                                ),
                                OneOf(fact_id="kind", options=("a",)),
                            )
                        ),
                    )
                ),
                outcome=Outcome.REJECT,
                priority=2,
                source_clause=CLAUSE,
            ),
        ),
    )


def codes(rs: RuleSet) -> set[ViolationCode]:
    with pytest.raises(RuleSetInvalid) as info:
        validate_rule_set(rs)
    return {v.code for v in info.value.violations}


def test_valid_round_trip() -> None:
    rs = valid_set()
    validate_rule_set(rs)
    assert RuleSet.model_validate_json(rs.model_dump_json()) == rs
    assert rs.schema_version == RULESET_SCHEMA_VERSION


def test_numbers_serialize_as_strings() -> None:
    data = json.loads(valid_set().model_dump_json())
    assert data["questions"][1]["trigger"]["value"]["value"] == "12.5"
    assert data["facts"][0]["valid_range"]["lower"] == "0"


@pytest.mark.parametrize("bad", [14.0, True, float("nan"), "NaN", "Infinity", "abc"])
def test_numbers_reject_floats_and_non_finite(bad: object) -> None:
    with pytest.raises(ValidationError):
        NumberValue(value=bad)  # type: ignore[arg-type]


def test_json_float_is_rejected() -> None:
    with pytest.raises(ValidationError):
        NumberValue.model_validate_json('{"type":"number","value":14.0}')
    assert NumberValue.model_validate_json('{"type":"number","value":"14.0"}').value == Decimal(
        "14.0"
    )


def test_duplicate_order() -> None:
    rs = valid_set()
    qs = (rs.questions[0], rs.questions[1].model_copy(update={"order": 1}))
    assert ViolationCode.DUPLICATE_ORDER in codes(rs.model_copy(update={"questions": qs}))


def test_fact_with_two_questions() -> None:
    rs = valid_set()
    qs = (
        *rs.questions,
        Question(id="q3", fact_id="volts", text="Again?", order=3, source_clause=CLAUSE),
    )
    assert ViolationCode.FACT_HAS_MULTIPLE_QUESTIONS in codes(
        rs.model_copy(update={"questions": qs})
    )


def test_question_and_trigger_unknown_fact() -> None:
    rs = valid_set()
    qs = (
        Question(id="q3", fact_id="nope", text="?", order=3, source_clause=CLAUSE),
        Question(
            id="q4",
            fact_id="kind",
            text="?",
            order=4,
            source_clause=CLAUSE,
            trigger=Comparison(fact_id="ghost", op="eq", value=BooleanValue(value=True)),
        ),
    )
    found = codes(rs.model_copy(update={"questions": (*rs.questions, *qs)}))
    assert {ViolationCode.QUESTION_UNKNOWN_FACT, ViolationCode.TRIGGER_UNKNOWN_FACT} <= found


def test_rule_unknown_fact_names_the_rule() -> None:
    rs = valid_set().model_copy(update={"rules": (rule("bad", "ghost"),)})
    with pytest.raises(RuleSetInvalid) as info:
        validate_rule_set(rs)
    v = info.value.violations[0]
    assert (v.code, v.object_kind, v.object_id) == (ViolationCode.RULE_UNKNOWN_FACT, "rule", "bad")


def test_trigger_cycle() -> None:
    def trig(fact: str) -> Comparison:
        return Comparison(fact_id=fact, op="eq", value=BooleanValue(value=True))

    rs = RuleSet(
        facts=(
            Fact(id="a", name="A", type=FactType.BOOLEAN),
            Fact(id="b", name="B", type=FactType.BOOLEAN),
        ),
        questions=(
            Question(
                id="qa", fact_id="a", text="A?", order=1, trigger=trig("b"), source_clause=CLAUSE
            ),
            Question(
                id="qb", fact_id="b", text="B?", order=2, trigger=trig("a"), source_clause=CLAUSE
            ),
        ),
    )
    assert ViolationCode.TRIGGER_CYCLE in codes(rs)
    self_ref = RuleSet(
        facts=(Fact(id="a", name="A", type=FactType.BOOLEAN),),
        questions=(
            Question(
                id="qa", fact_id="a", text="A?", order=1, trigger=trig("a"), source_clause=CLAUSE
            ),
        ),
    )
    assert ViolationCode.TRIGGER_CYCLE in codes(self_ref)


def test_unsupported_schema_version_and_duplicate_id() -> None:
    rs = valid_set().model_copy(update={"schema_version": 99, "rules": (rule(), rule())})
    assert {ViolationCode.UNSUPPORTED_SCHEMA_VERSION, ViolationCode.DUPLICATE_ID} <= codes(rs)


def test_interval_boundaries() -> None:
    closed_a, closed_b = iv("1.20", "1.25", True, True), iv("1.25", "1.28", True, True)
    assert closed_a.overlaps(closed_b) and closed_b.overlaps(closed_a)
    half_open = iv("1.20", "1.25", True, False)
    assert not half_open.overlaps(closed_b) and not closed_b.overlaps(half_open)


def test_point_in_gap() -> None:
    low, high = iv(None, "14.0", False, True), iv("14.1", None, True, False)
    point = Decimal("14.05")
    assert not low.contains(point) and not high.contains(point)
    assert not low.overlaps(high)
    assert low.contains(Decimal("14.0")) and high.contains(Decimal("14.1"))


@pytest.mark.parametrize(
    "args",
    [
        (None, "1", True, True),
        ("1", None, True, True),
        ("2", "1", True, True),
        ("1", "1", True, False),
    ],
)
def test_invalid_intervals(args: tuple[str | None, str | None, bool, bool]) -> None:
    with pytest.raises(ValidationError):
        iv(*args)


def test_float_interval_bound_rejected() -> None:
    with pytest.raises(ValidationError):
        Interval(lower=1.5, upper=2, lower_closed=True, upper_closed=True)  # type: ignore[arg-type]


def test_source_clause_span() -> None:
    with pytest.raises(ValidationError):
        SourceClause(document_id="d", char_start=5, char_end=5)


def test_hash_stable_across_key_order_and_decimal_spelling() -> None:
    r = rule()
    data = json.loads(r.model_dump_json())
    shuffled = json.dumps(dict(reversed(list(data.items()))))
    assert canonical_bytes(Rule.model_validate_json(shuffled)) == canonical_bytes(r)
    assert content_hash(Rule.model_validate_json(shuffled)) == content_hash(r)
    spelled = rule().model_copy(
        update={"condition": InRange(fact_id="volts", interval=iv("12.00", "14.0", True, True))}
    )
    assert content_hash(spelled) == content_hash(r)


def test_hash_changes_with_any_field() -> None:
    base = content_hash(rule())
    assert content_hash(rule(priority=2)) != base
    assert content_hash(rule("r9")) != base
    assert content_hash(rule().model_copy(update={"outcome": Outcome.REPAIR})) != base
    assert content_hash(rule(fact="other")) != base


def test_fact_type_specific_fields() -> None:
    with pytest.raises(ValidationError):
        Fact(id="a", name="A", type=FactType.TEXT, valid_range=iv("0", "1", True, True))
    with pytest.raises(ValidationError):
        Fact(id="a", name="A", type=FactType.CHOICE)
    with pytest.raises(ValidationError):
        Fact(id="a", name="A", type=FactType.BOOLEAN, options=("x",))


def test_number_fact_needs_valid_range_and_name_limit() -> None:
    with pytest.raises(ValidationError):
        Fact(id="a", name="A", type=FactType.NUMBER)
    with pytest.raises(ValidationError):
        Fact(id="a", name="x" * 101, type=FactType.BOOLEAN)


def test_question_text_limit_and_priority_default() -> None:
    with pytest.raises(ValidationError):
        Question(id="q", fact_id="volts", text="x" * 301, order=1, source_clause=CLAUSE)
    cond = InRange(fact_id="volts", interval=iv("1", "2", True, True))
    assert Rule(id="r", condition=cond, outcome=Outcome.REJECT, source_clause=CLAUSE).priority == 0


def with_rule(condition: object, extra_facts: tuple[Fact, ...] = ()) -> RuleSet:
    base = valid_set()
    bad = Rule(id="bad", condition=condition, outcome=Outcome.REJECT, source_clause=CLAUSE)  # type: ignore[arg-type]
    return base.model_copy(update={"rules": (bad,), "facts": (*base.facts, *extra_facts)})


def test_text_and_file_facts_cannot_appear_in_conditions() -> None:
    note = Fact(id="note", name="Note", type=FactType.TEXT)
    cond = Comparison(fact_id="note", op="eq", value=TextValue(value="x"))
    assert ViolationCode.UNTRUSTED_FACT_IN_CONDITION in codes(with_rule(cond, (note,)))
    photo = Comparison(fact_id="photo", op="eq", value=BooleanValue(value=True))
    assert ViolationCode.UNTRUSTED_FACT_IN_CONDITION in codes(with_rule(photo))
    trigger_on_text = valid_set().model_copy(
        update={
            "facts": (*valid_set().facts, note),
            "questions": (
                Question(
                    id="q9", fact_id="kind", text="?", order=9, source_clause=CLAUSE, trigger=cond
                ),
            ),
        }
    )
    assert ViolationCode.UNTRUSTED_FACT_IN_CONDITION in codes(trigger_on_text)


def test_term_type_mismatches() -> None:
    wrong = [
        InRange(fact_id="swollen", interval=iv("0", "1", True, True)),
        Comparison(fact_id="swollen", op="lt", value=BooleanValue(value=True)),
        Comparison(fact_id="volts", op="eq", value=BooleanValue(value=True)),
        Comparison(fact_id="kind", op="eq", value=TextValue(value="a")),
        OneOf(fact_id="tags", options=("x",)),
        Includes(fact_id="kind", options=("a",)),
    ]
    for cond in wrong:
        assert ViolationCode.TERM_TYPE_MISMATCH in codes(with_rule(cond)), cond


def test_choice_terms_and_unknown_options() -> None:
    validate_rule_set(with_rule(OneOf(fact_id="kind", options=("a", "b"))))
    validate_rule_set(with_rule(Includes(fact_id="tags", options=("x",))))
    assert ViolationCode.UNKNOWN_OPTION in codes(with_rule(OneOf(fact_id="kind", options=("zz",))))


def test_duplicate_fact_name_is_case_insensitive() -> None:
    base = valid_set()
    dup = Fact(id="other", name="VOLTS", type=FactType.BOOLEAN)
    assert ViolationCode.DUPLICATE_NAME in codes(
        base.model_copy(update={"facts": (*base.facts, dup)})
    )


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("100", "100"),
        ("1E+2", "100"),
        ("0.50", "0.5"),
        ("-0.0", "0"),
        ("10.10", "10.1"),
        ("1", "1"),
    ],
)
def test_canonical_decimal(raw: str, expected: str) -> None:
    assert canonical_decimal(Decimal(raw)) == expected


@pytest.mark.parametrize(
    "bad", ["1_000", "١٢٣", "1e999", "1" * 60, "0." + "1" * 60, " ", "1e", "0x10"]
)
def test_number_text_is_strict(bad: str) -> None:
    with pytest.raises(ValidationError):
        NumberValue(value=bad)  # type: ignore[arg-type]


def test_hash_changes_with_bounds_and_closedness() -> None:
    def hashed(lo: str, lc: bool) -> str:
        cond = InRange(fact_id="volts", interval=iv(lo, "14", lc, True))
        return content_hash(rule().model_copy(update={"condition": cond}))

    assert hashed("12", True) != hashed("13", True)
    assert hashed("12", True) != hashed("12", False)


def test_date_values_hash_and_compare() -> None:
    rs = valid_set()
    cond = Comparison(fact_id="bought", op="lt", value=DateValue(value=date(2026, 5, 1)))
    validate_rule_set(with_rule(cond))
    assert content_hash(rs.rules[1]) == content_hash(rs.rules[1])
    assert canonical_bytes(rs.rules[1]) != b""


def test_empty_operands_and_options_rejected() -> None:
    with pytest.raises(ValidationError):
        And(operands=())
    with pytest.raises(ValidationError):
        OneOf(fact_id="kind", options=())
    with pytest.raises(ValidationError):
        Fact(id="a", name="A", type=FactType.CHOICE, options=("",))


def test_three_node_cycle_and_multiple_passes_collected() -> None:
    def trig(fact: str) -> Comparison:
        return Comparison(fact_id=fact, op="eq", value=BooleanValue(value=True))

    facts = tuple(Fact(id=i, name=i.upper(), type=FactType.BOOLEAN) for i in "abc")
    qs = tuple(
        Question(id=f"q{a}", fact_id=a, text="?", order=n, trigger=trig(b), source_clause=CLAUSE)
        for n, (a, b) in enumerate([("a", "b"), ("b", "c"), ("c", "a")])
    )
    rs = RuleSet(facts=facts, questions=qs, rules=(rule("r", "ghost"),))
    assert {ViolationCode.TRIGGER_CYCLE, ViolationCode.RULE_UNKNOWN_FACT} <= codes(rs)


def test_duplicate_ids_stop_later_passes() -> None:
    base = valid_set()
    dup = base.model_copy(update={"facts": (*base.facts, base.facts[0])})
    assert codes(dup) == {ViolationCode.DUPLICATE_ID}


def test_version_matches_package_metadata() -> None:
    from importlib.metadata import version

    assert version("engine") == ENGINE_VERSION
