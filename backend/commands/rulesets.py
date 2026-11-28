"""Loading a stored Rule Set: refuse an unsupported schema version before any partial load."""

import json
from typing import Any

from engine import RULESET_SCHEMA_VERSION, RuleSet


class UnsupportedRuleSetVersion(Exception):  # noqa: N818 - domain name, not a generic error
    def __init__(self, found: object) -> None:
        self.found = found
        super().__init__(
            f"Rule Set schema version {found!r} is not supported "
            f"(supported: {RULESET_SCHEMA_VERSION})"
        )


def load_rule_set(stored: str | bytes | dict[str, Any]) -> RuleSet:
    """Parse a stored Rule Set. The version is read first, so a newer or older shape never
    gets partly interpreted by the current models."""
    raw = json.loads(stored) if isinstance(stored, str | bytes) else stored
    version = raw.get("schema_version") if isinstance(raw, dict) else None
    if version != RULESET_SCHEMA_VERSION or isinstance(version, bool):
        raise UnsupportedRuleSetVersion(version)
    return RuleSet.model_validate(raw)
