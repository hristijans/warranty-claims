"""Canonical serialization and content hash.

Stable across JSON key order and decimal spelling. Collection order is significant: facts,
questions, rules, operands and options hash in the order given, so reordering counts as an edit.
"""

import hashlib
import json
from datetime import date
from decimal import Decimal
from enum import Enum
from typing import Any

from pydantic import BaseModel

from engine.numbers import canonical_decimal


def _canonicalize(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _canonicalize(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_canonicalize(v) for v in value]
    if isinstance(value, Decimal):
        return canonical_decimal(value)
    return value


def canonical_bytes(model: BaseModel) -> bytes:
    data = _canonicalize(model.model_dump(mode="python"))
    return json.dumps(
        data, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=_default
    ).encode("utf-8")


def _default(value: Any) -> Any:
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Enum):
        return value.value
    raise TypeError(f"cannot serialize {type(value).__name__}")


def content_hash(model: BaseModel) -> str:
    return hashlib.sha256(canonical_bytes(model)).hexdigest()
