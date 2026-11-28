"""Canonical serialization and content hash, stable across key order and decimal spelling."""

import hashlib
import json
from decimal import Decimal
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
    if hasattr(value, "isoformat"):
        return value.isoformat()
    if hasattr(value, "value"):
        return value.value
    raise TypeError(f"cannot serialize {type(value).__name__}")


def content_hash(model: BaseModel) -> str:
    return hashlib.sha256(canonical_bytes(model)).hexdigest()
