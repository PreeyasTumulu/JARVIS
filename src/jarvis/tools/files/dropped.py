"""The file you dropped on the notch last (Phase 59, ADR-185)."""

from __future__ import annotations

import time
from collections.abc import Callable

DROPPED_S = 600.0  # "this file" means it for this long
SUM_UP_DROPPED = "sum up the file I dropped"
SEND_DROPPED = "send the file I dropped to my phone"


class Dropped:
    """The file you dropped on the notch last: what "this file" means for a while."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._path, self._at = "", float("-inf")

    def put(self, path: str) -> None:
        self._path, self._at = path, self._clock()

    @property
    def path(self) -> str:
        return self._path if self._clock() - self._at < DROPPED_S else ""

    def request(self, text: str) -> tuple[str, dict[str, str]] | None:
        """The tool call behind the two buttons, which are also said as words."""
        words = " ".join(text.casefold().strip(" .!?").split())
        if not self.path:
            return None
        if words == SUM_UP_DROPPED.casefold():
            return "read_file", {"path": self.path}
        if words == SEND_DROPPED.casefold():
            return "send_to_phone", {"item": self.path}
        return None
