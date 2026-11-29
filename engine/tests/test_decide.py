import random
from datetime import date
from decimal import Decimal
from typing import Any

from hypothesis import given
from hypothesis import strategies as st

from engine import (
    ENGINE_VERSION,
    And,
    BooleanValue,
    Comparison,
    Condition,
    Declined,
    Escalation,
    EscalationReason,
    Fact,
    FactType,
    InRange,
    Interval,
    NextQuestion,
    Not,
    Outcome,
    Question,
    Recommendation,
    Rule,
    RuleSet,
    SourceClause,
    evaluate,
)

D = Decimal
AS_OF = date(2026, 1, 15)
CLAUSE = SourceClause(document_id="d", char_start=0, char_end=10)


def num(lo: str, hi: str) -> Interval:
    return Interval(lower=D(lo), upper=D(hi), lower_closed=True, upper_closed=True)


def rule(rid: str, cond: Condition, outcome: Outcome, priority: int = 0) -> Rule:
    return Rule(id=rid, condition=cond, outcome=outcome, priority=priority, source_clause=CLAUSE)


def question(qid: str, fact: str, order: int, trigger: Condition | None = None) -> Question:
    return Question(
        id=qid, fact_id=fact, text="?", order=order, trigger=trigger, source_clause=CLAUSE
    )


def yes(fact: str) -> Condition:
    return Comparison(fact_id=fact, op="eq", value=BooleanValue(value=True))


def flags(*names: str) -> tuple[Fact, ...]:
    return tuple(Fact(id=n, name=n.upper(), type=FactType.BOOLEAN) for n in names)


def test_asks_lowest_order_askable_question_and_echoes_version_and_date() -> None:
    rs = RuleSet(
        facts=flags("a", "b", "c"),
        questions=(
            question("qc", "c", 3),
            question("qa", "a", 1),
            question("qb", "b", 2, yes("a")),
        ),
    )
    first = evaluate(rs, {}, AS_OF)
    assert first == NextQuestion("qa", "a", AS_OF)
    assert first.engine_version == ENGINE_VERSION
    # b is not askable until a is yes; c comes next when a is no
    assert evaluate(rs, {"a": False}, AS_OF) == NextQuestion("qc", "c", AS_OF)
    assert evaluate(rs, {"a": True}, AS_OF) == NextQuestion("qb", "b", AS_OF)
    assert evaluate(rs, {"a": Declined}, AS_OF) == NextQuestion("qc", "c", AS_OF)


def test_recommendation_carries_deciding_and_matching_rules_and_clause() -> None:
    other = SourceClause(document_id="d", char_start=20, char_end=30)
    rs = RuleSet(
        facts=flags("a", "b"),
        rules=(
            rule("r1", yes("a"), Outcome.REPAIR, 1),
            Rule(
                id="r2",
                condition=yes("b"),
                outcome=Outcome.REPLACE,
                priority=5,
                source_clause=other,
            ),
            rule("r3", Not(operand=yes("a")), Outcome.REJECT, 0),
        ),
    )
    result = evaluate(rs, {"a": True, "b": True}, AS_OF)
    assert isinstance(result, Recommendation)
    assert (result.outcome, result.deciding_rule_id, result.matching_rule_ids) == (
        Outcome.REPLACE,
        "r2",
        ("r1", "r2"),
    )
    assert result.source_clause == other


def test_unknown_rule_of_equal_or_higher_priority_escalates() -> None:
    rs = RuleSet(
        facts=flags("a", "b"),
        rules=(rule("r1", yes("a"), Outcome.REPLACE, 1), rule("r2", yes("b"), Outcome.REJECT, 1)),
    )
    result = evaluate(rs, {"a": True, "b": Declined}, AS_OF)
    assert result == Escalation(EscalationReason.UNRESOLVED_FACT, ("r2",), ("b",), AS_OF)
    lower = RuleSet(
        facts=rs.facts,
        rules=(rule("r1", yes("a"), Outcome.REPLACE, 2), rule("r2", yes("b"), Outcome.REJECT, 1)),
    )
    assert isinstance(evaluate(lower, {"a": True, "b": Declined}, AS_OF), Recommendation)
    none_true = evaluate(rs, {"a": False, "b": Declined}, AS_OF)
    assert (
        isinstance(none_true, Escalation) and none_true.reason is EscalationReason.UNRESOLVED_FACT
    )


def test_conflict_and_rule_escalation() -> None:
    rs = RuleSet(
        facts=flags("a"),
        rules=(rule("r1", yes("a"), Outcome.REPLACE, 1), rule("r2", yes("a"), Outcome.REJECT, 1)),
    )
    assert evaluate(rs, {"a": True}, AS_OF) == Escalation(
        EscalationReason.CONFLICT, ("r1", "r2"), (), AS_OF
    )
    agreed = RuleSet(
        facts=rs.facts,
        rules=(rule("r1", yes("a"), Outcome.REPLACE, 1), rule("r2", yes("a"), Outcome.REPLACE, 1)),
    )
    assert isinstance(evaluate(agreed, {"a": True}, AS_OF), Recommendation)
    esc = RuleSet(facts=rs.facts, rules=(rule("r1", yes("a"), Outcome.ESCALATE, 1),))
    assert evaluate(esc, {"a": True}, AS_OF) == Escalation(
        EscalationReason.RULE, ("r1",), (), AS_OF
    )


def test_gap_and_no_supporting_clause() -> None:
    fact = Fact(id="v", name="V", type=FactType.NUMBER, valid_range=num("0", "20"))
    rs = RuleSet(
        facts=(fact,),
        rules=(
            rule("low", InRange(fact_id="v", interval=num("12.0", "14.0")), Outcome.REPLACE),
            rule("high", InRange(fact_id="v", interval=num("14.1", "15.0")), Outcome.REPAIR),
        ),
    )
    gap = evaluate(rs, {"v": D("14.05")}, AS_OF)
    assert isinstance(gap, Escalation) and gap.reason is EscalationReason.GAP
    assert gap.fact_ids == ("v",) and gap.rule_ids == ("high", "low")
    first = evaluate(rs, {"v": D(12)}, AS_OF)
    assert isinstance(first, Recommendation) and first.deciding_rule_id == "low"
    beyond = evaluate(rs, {"v": D(19)}, AS_OF)
    assert (
        isinstance(beyond, Escalation) and beyond.reason is EscalationReason.GAP
    )  # uncovered tail
    single = RuleSet(facts=(fact,), rules=(rs.rules[0],))
    outside = evaluate(single, {"v": D(19)}, AS_OF)
    assert isinstance(outside, Escalation)
    assert outside.reason is EscalationReason.NO_SUPPORTING_CLAUSE


def test_a_rule_set_about_another_product_needs_no_engine_change() -> None:
    years = Fact(
        id="years", name="Years since purchase", type=FactType.NUMBER, valid_range=num("0", "50")
    )
    rs = RuleSet(
        facts=(years,),
        questions=(question("q", "years", 1),),
        rules=(
            rule("warranty", InRange(fact_id="years", interval=num("0", "2")), Outcome.REPLACE),
            rule(
                "expired",
                InRange(
                    fact_id="years",
                    interval=Interval(
                        lower=D(2), upper=None, lower_closed=False, upper_closed=False
                    ),
                ),
                Outcome.REJECT,
            ),
        ),
    )
    assert evaluate(rs, {}, AS_OF) == NextQuestion("q", "years", AS_OF)
    result = evaluate(rs, {"years": D(1)}, AS_OF)
    assert isinstance(result, Recommendation) and result.outcome is Outcome.REPLACE


names = ["a", "b", "c"]
conds = st.recursive(
    st.sampled_from(names).map(yes),
    lambda inner: st.one_of(
        st.lists(inner, min_size=1, max_size=2).map(lambda xs: And(operands=tuple(xs))),
        inner.map(lambda x: Not(operand=x)),
    ),
    max_leaves=4,
)
rule_lists = st.lists(
    st.tuples(conds, st.sampled_from(list(Outcome)), st.integers(0, 3)), min_size=1, max_size=5
)
answer_maps = st.dictionaries(st.sampled_from(names), st.booleans())


def build(specs: list[tuple[Condition, Outcome, int]]) -> RuleSet:
    rules = tuple(rule(f"r{i}", c, o, p) for i, (c, o, p) in enumerate(specs))
    questions = tuple(question(f"q{n}", n, i) for i, n in enumerate(names))
    return RuleSet(facts=flags(*names), questions=questions, rules=rules)


def key(result: Any) -> Any:
    return result


@given(rule_lists, answer_maps, st.sets(st.sampled_from(names)))
def test_declining_never_turns_an_escalation_or_reject_into_replace_or_repair(
    specs: list[tuple[Condition, Outcome, int]], answers: dict[str, bool], declined: set[str]
) -> None:
    rs = build(specs)
    full = {n: answers.get(n, Declined) for n in names}
    before = evaluate(rs, full, AS_OF)
    after = evaluate(rs, {**full, **dict.fromkeys(declined, Declined)}, AS_OF)
    softer = isinstance(before, Escalation) or (
        isinstance(before, Recommendation) and before.outcome is Outcome.REJECT
    )
    if softer:
        assert not (
            isinstance(after, Recommendation) and after.outcome in (Outcome.REPLACE, Outcome.REPAIR)
        )


@given(rule_lists, answer_maps, st.randoms(use_true_random=False))
def test_shuffling_rules_questions_and_answers_never_changes_the_result(
    specs: list[tuple[Condition, Outcome, int]], answers: dict[str, bool], rnd: random.Random
) -> None:
    rs = build(specs)
    rules, questions = list(rs.rules), list(rs.questions)
    rnd.shuffle(rules)
    rnd.shuffle(questions)
    shuffled = RuleSet(facts=rs.facts, questions=tuple(questions), rules=tuple(rules))
    items = list(answers.items())
    rnd.shuffle(items)
    assert evaluate(rs, answers, AS_OF) == evaluate(shuffled, dict(items), AS_OF)
