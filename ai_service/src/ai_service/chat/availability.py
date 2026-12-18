"""Whether the model answered the last time it was asked (Story 6.6).

A model failure marks chat down; the next success, or the end of the window, marks it up again.
This is a hint for the chooser, never a record: it lives in memory and starts "up".
"""

import time
from collections.abc import Callable

WINDOW_SECONDS = 120.0


class Availability:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._failed_at: float | None = None

    def failure(self) -> None:
        self._failed_at = self._clock()

    def success(self) -> None:
        self._failed_at = None

    @property
    def up(self) -> bool:
        return self._failed_at is None or self._clock() - self._failed_at > WINDOW_SECONDS
