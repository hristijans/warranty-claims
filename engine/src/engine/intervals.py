"""Intervals over a continuous number line with explicit closedness at each end."""

from decimal import Decimal
from typing import Self

from pydantic import BaseModel, ConfigDict, model_validator

from engine.numbers import StrictDecimal


class Interval(BaseModel):
    """Bounds are None when unbounded; an unbounded side must be open."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    lower: StrictDecimal | None
    upper: StrictDecimal | None
    lower_closed: bool
    upper_closed: bool

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.lower is None and self.lower_closed:
            raise ValueError("an unbounded lower end must be open")
        if self.upper is None and self.upper_closed:
            raise ValueError("an unbounded upper end must be open")
        if self.lower is not None and self.upper is not None:
            if self.lower > self.upper:
                raise ValueError("lower bound is above upper bound")
            if self.lower == self.upper and not (self.lower_closed and self.upper_closed):
                raise ValueError("an interval with equal bounds must be closed at both ends")
        return self

    def contains(self, value: Decimal) -> bool:
        if self.lower is not None:
            if value < self.lower or (value == self.lower and not self.lower_closed):
                return False
        if self.upper is not None:
            if value > self.upper or (value == self.upper and not self.upper_closed):
                return False
        return True

    def overlaps(self, other: "Interval") -> bool:
        return _starts_before_end(self, other) and _starts_before_end(other, self)


def _starts_before_end(a: Interval, b: Interval) -> bool:
    """True when a's lower end lies before b's upper end, so the two can share a point."""
    if a.lower is None or b.upper is None:
        return True
    if a.lower < b.upper:
        return True
    return a.lower == b.upper and a.lower_closed and b.upper_closed
