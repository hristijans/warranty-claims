"""Exact decimal numbers: floats are rejected, values serialize as strings."""

from decimal import Decimal, InvalidOperation
from typing import Annotated, Any

from pydantic import BeforeValidator


def _parse(value: Any) -> Decimal:
    if isinstance(value, bool) or isinstance(value, float):
        raise ValueError("numbers must be strings, integers or Decimal, never float or bool")
    if isinstance(value, Decimal):
        parsed = value
    elif isinstance(value, int):
        parsed = Decimal(value)
    elif isinstance(value, str):
        try:
            parsed = Decimal(value.strip())
        except InvalidOperation as exc:
            raise ValueError(f"not a decimal number: {value!r}") from exc
    else:
        raise ValueError(f"not a decimal number: {value!r}")
    if not parsed.is_finite():
        raise ValueError("number must be finite")
    return parsed


StrictDecimal = Annotated[Decimal, BeforeValidator(_parse)]


def canonical_decimal(value: Decimal) -> str:
    """Plain-notation string with no trailing zeros, so 1.20 and 1.2 are one value."""
    if value == 0:
        return "0"
    return format(value.normalize(), "f")
