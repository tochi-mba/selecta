"""A clock that stands still until a test moves it."""

from __future__ import annotations


class Clock:
    """Pass it where code takes a `clock=` callable: it reads `now` and moves only when a test
    sets `now`, calls `advance`, or the code calls `sleep` (which it records in `slept`)."""

    def __init__(self, now: float = 1_000.0) -> None:
        self.now = now
        self.slept: list[float] = []

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds
