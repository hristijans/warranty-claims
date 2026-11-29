"""Pure domain engine. Imports nothing from the repo and no framework, DB or network."""

from engine.canonical import canonical_bytes, content_hash
from engine.evaluate import (
    Answers,
    AnswerValue,
    Declined,
    InvalidAnswer,
    Truth,
    Unknown,
    UntrustedFactInCondition,
    evaluate_condition,
)
from engine.findings import Finding, RangeAnalysis, analyze_ranges, find_range_findings
from engine.intervals import Interval
from engine.numbers import StrictDecimal, canonical_decimal
from engine.schema import (
    And,
    BooleanValue,
    Comparison,
    Condition,
    DateValue,
    Fact,
    FactType,
    Includes,
    InRange,
    Not,
    NumberValue,
    OneOf,
    Or,
    Outcome,
    Question,
    Rule,
    RuleSet,
    SourceClause,
    TextValue,
    Value,
)
from engine.validation import RuleSetInvalid, Violation, ViolationCode, validate_rule_set
from engine.version import ENGINE_VERSION, RULESET_SCHEMA_VERSION

PACKAGE_NAME = "engine"

__all__ = [
    "Answers",
    "AnswerValue",
    "Declined",
    "InvalidAnswer",
    "Truth",
    "Unknown",
    "UntrustedFactInCondition",
    "evaluate_condition",
    "ENGINE_VERSION",
    "PACKAGE_NAME",
    "RULESET_SCHEMA_VERSION",
    "And",
    "BooleanValue",
    "Comparison",
    "Condition",
    "DateValue",
    "Fact",
    "Finding",
    "FactType",
    "Includes",
    "InRange",
    "Interval",
    "Not",
    "NumberValue",
    "OneOf",
    "Or",
    "Outcome",
    "Question",
    "Rule",
    "RuleSet",
    "RuleSetInvalid",
    "SourceClause",
    "StrictDecimal",
    "TextValue",
    "Value",
    "Violation",
    "RangeAnalysis",
    "analyze_ranges",
    "find_range_findings",
    "ViolationCode",
    "canonical_bytes",
    "canonical_decimal",
    "content_hash",
    "validate_rule_set",
]
