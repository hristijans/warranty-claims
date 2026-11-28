"""The Rule Set: the single typed definition used for drafting, review and evaluation."""

from datetime import date
from enum import StrEnum
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from engine.intervals import Interval
from engine.numbers import StrictDecimal
from engine.version import RULESET_SCHEMA_VERSION


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class FactType(StrEnum):
    NUMBER = "number"
    BOOLEAN = "boolean"
    DATE = "date"
    TEXT = "text"
    CHOICE = "choice"
    MULTI_CHOICE = "multi_choice"
    FILE = "file"


class Outcome(StrEnum):
    REPLACE = "replace"
    REPAIR = "repair"
    REJECT = "reject"
    ESCALATE = "escalate"


class Fact(_Model):
    id: str = Field(min_length=1)
    name: str = Field(min_length=1, max_length=100)
    type: FactType
    unit: str | None = None
    valid_range: Interval | None = None
    options: tuple[Annotated[str, Field(min_length=1)], ...] = ()

    @model_validator(mode="after")
    def _type_specific(self) -> Self:
        if self.type is FactType.NUMBER and self.valid_range is None:
            raise ValueError("number facts need a valid range")
        if self.valid_range is not None and self.type is not FactType.NUMBER:
            raise ValueError("only number facts have a valid range")
        has_options = self.type in (FactType.CHOICE, FactType.MULTI_CHOICE)
        if has_options and not self.options:
            raise ValueError("choice facts need options")
        if not has_options and self.options:
            raise ValueError("only choice facts have options")
        return self

    @field_validator("options")
    @classmethod
    def _unique_options(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len(set(value)) != len(value):
            raise ValueError("options must be unique")
        return value


class NumberValue(_Model):
    type: Literal["number"] = "number"
    value: StrictDecimal


class BooleanValue(_Model):
    type: Literal["boolean"] = "boolean"
    value: bool


class DateValue(_Model):
    type: Literal["date"] = "date"
    value: date


class TextValue(_Model):
    type: Literal["text"] = "text"
    value: str


Value = Annotated[
    NumberValue | BooleanValue | DateValue | TextValue,
    Field(discriminator="type"),
]


class Comparison(_Model):
    kind: Literal["cmp"] = "cmp"
    fact_id: str = Field(min_length=1)
    op: Literal["eq", "ne", "lt", "le", "gt", "ge"]
    value: Value


class InRange(_Model):
    kind: Literal["range"] = "range"
    fact_id: str = Field(min_length=1)
    interval: Interval


class OneOf(_Model):
    """A single-choice fact's answer is one of these options."""

    kind: Literal["one_of"] = "one_of"
    fact_id: str = Field(min_length=1)
    options: tuple[Annotated[str, Field(min_length=1)], ...] = Field(min_length=1)


class Includes(_Model):
    """A multi-choice fact's answer includes at least one of these options."""

    kind: Literal["includes"] = "includes"
    fact_id: str = Field(min_length=1)
    options: tuple[Annotated[str, Field(min_length=1)], ...] = Field(min_length=1)


class And(_Model):
    kind: Literal["and"] = "and"
    operands: tuple["Condition", ...] = Field(min_length=1)


class Or(_Model):
    kind: Literal["or"] = "or"
    operands: tuple["Condition", ...] = Field(min_length=1)


class Not(_Model):
    kind: Literal["not"] = "not"
    operand: "Condition"


Condition = Annotated[
    Comparison | InRange | OneOf | Includes | And | Or | Not,
    Field(discriminator="kind"),
]

for _model in (And, Or, Not):
    _model.model_rebuild()


class SourceClause(_Model):
    document_id: str = Field(min_length=1)
    char_start: int = Field(ge=0)
    char_end: int = Field(ge=0)

    @model_validator(mode="after")
    def _after_start(self) -> Self:
        if self.char_end <= self.char_start:
            raise ValueError("char_end must be greater than char_start")
        return self


class Question(_Model):
    id: str = Field(min_length=1)
    fact_id: str = Field(min_length=1)
    text: str = Field(min_length=1, max_length=300)
    order: int
    trigger: Condition | None = None
    source_clause: SourceClause


class Rule(_Model):
    id: str = Field(min_length=1)
    condition: Condition
    outcome: Outcome
    priority: int = 0
    source_clause: SourceClause


class RuleSet(_Model):
    schema_version: int = RULESET_SCHEMA_VERSION
    facts: tuple[Fact, ...] = ()
    questions: tuple[Question, ...] = ()
    rules: tuple[Rule, ...] = ()
