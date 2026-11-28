"""Loading a stored Rule Set: refuse an unsupported schema version before any partial load."""

import json
from typing import Any

from pydantic import ValidationError

from engine import RULESET_SCHEMA_VERSION, RuleSet


class StoredRuleSetUnusable(Exception):  # noqa: N818 - domain name, not a generic error
    """Base: a stored Rule Set cannot be loaded; callers catch this one type."""


class UnsupportedRuleSetVersion(StoredRuleSetUnusable):
    def __init__(self, found: object) -> None:
        self.found = found
        super().__init__(
            f"Rule Set schema version {found!r} is not supported "
            f"(supported: {RULESET_SCHEMA_VERSION})"
        )


def load_rule_set(stored: str | bytes | dict[str, Any]) -> RuleSet:
    """Parse a stored Rule Set. The version is read first, so a newer or older shape never
    gets partly interpreted by the current models."""
    try:
        raw = json.loads(stored) if isinstance(stored, str | bytes) else stored
    except ValueError as exc:
        raise StoredRuleSetUnusable("stored Rule Set is not valid JSON") from exc
    version = raw.get("schema_version") if isinstance(raw, dict) else None
    if type(version) is not int or version != RULESET_SCHEMA_VERSION:
        raise UnsupportedRuleSetVersion(version)
    try:
        return RuleSet.model_validate(raw)
    except ValidationError as exc:
        raise StoredRuleSetUnusable("stored Rule Set does not match its schema") from exc
