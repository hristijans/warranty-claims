"""Reference checks: things that use a target and so block deleting it."""

from collections.abc import Callable
from dataclasses import dataclass


@dataclass(frozen=True)
class ReferenceCheck:
    things: str  # plural noun of the referencing thing, e.g. "battery types"
    count: Callable[[int], int]  # number of references to the given target id


@dataclass(frozen=True)
class Usage:
    things: str
    count: int


class ReferenceRegistry:
    def __init__(self) -> None:
        self._checks: list[ReferenceCheck] = []

    def register(self, check: ReferenceCheck) -> None:
        self._checks.append(check)

    def usages(self, target_id: int) -> list[Usage]:
        found = [Usage(check.things, check.count(target_id)) for check in self._checks]
        return [usage for usage in found if usage.count > 0]

    def in_use_count(self, target_id: int) -> int:
        return sum(usage.count for usage in self.usages(target_id))
