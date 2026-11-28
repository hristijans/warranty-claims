import json
from datetime import date
from decimal import Decimal

import pytest
from pydantic import ValidationError

from engine import (
    RULESET_SCHEMA_VERSION,
    And,
    Comparison,
    Fact,
    FactType,
    InRange,
    Interval,
    Not,
    Or,
    Outcome,
    Question,
    Rule,
    RuleSet,
    RuleSetInvalid,
    SourceClause,
    ViolationCode,
    canonical_bytes,
    content_hash,
    validate_rule_set,
)
from engine.schema import BooleanValue, DateValue, NumberValue, TextValue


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
            Fact(id="volts", type=FactType.NUMBER, unit="V", valid_range=iv("0", "20", True, True)),
            Fact(id="swollen", type=FactType.BOOLEAN),
            Fact(id="bought", type=FactType.DATE),
            Fact(id="note", type=FactType.TEXT),
            Fact(id="kind", type=FactType.CHOICE, options=("a", "b")),
        ),
        questions=(
            Question(id="q1", fact_id="volts", text="Voltage?", order=1),
            Question(
                id="q2",
                fact_id="swollen",
                text="Swollen?",
                order=2,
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
                                Comparison(fact_id="note", op="ne", value=TextValue(value="x")),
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
    qs = (*rs.questions, Question(id="q3", fact_id="volts", text="Again?", order=3))
    assert ViolationCode.FACT_HAS_MULTIPLE_QUESTIONS in codes(
        rs.model_copy(update={"questions": qs})
    )


def test_question_and_trigger_unknown_fact() -> None:
    rs = valid_set()
    qs = (
        Question(id="q3", fact_id="nope", text="?", order=3),
        Question(
            id="q4",
            fact_id="note",
            text="?",
            order=4,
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
        facts=(Fact(id="a", type=FactType.BOOLEAN), Fact(id="b", type=FactType.BOOLEAN)),
        questions=(
            Question(id="qa", fact_id="a", text="A?", order=1, trigger=trig("b")),
            Question(id="qb", fact_id="b", text="B?", order=2, trigger=trig("a")),
        ),
    )
    assert ViolationCode.TRIGGER_CYCLE in codes(rs)
    self_ref = RuleSet(
        facts=(Fact(id="a", type=FactType.BOOLEAN),),
        questions=(Question(id="qa", fact_id="a", text="A?", order=1, trigger=trig("a")),),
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
        Fact(id="a", type=FactType.TEXT, valid_range=iv("0", "1", True, True))
    with pytest.raises(ValidationError):
        Fact(id="a", type=FactType.CHOICE)
    with pytest.raises(ValidationError):
        Fact(id="a", type=FactType.BOOLEAN, options=("x",))
