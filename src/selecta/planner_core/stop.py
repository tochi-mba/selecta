"""Asking a mix plan that is running to stop.

A plan of a big library is tens of seconds of CPU on the Cloud API. Whoever runs one may hand the
planner a `Stop` with `watching(stop)`; `plan_set` calls `check()` before it chooses each song, so
a stopped plan ends within one song's work by raising `PlanStopped`. Nothing else changes: with no
`Stop` handed over (the Desktop app, the CLI, Lucy, tests) `check()` does nothing.

The `Stop` travels in a context variable rather than as an argument through every planner
function, so `build_vibe` and `plan_set` keep their signatures for their other callers.
`watching` must be entered on the thread that plans (`cloud_brain.plan_runs` does).
"""

from __future__ import annotations

import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

REPLACED = "replaced"
"""A newer plan for the same account asked for this one to stop."""
TOO_LONG = "too_long"
"""The plan ran past the time anyone could still be waiting for it."""


class PlanStopped(Exception):
    """The plan was asked to stop; `reason` is REPLACED or TOO_LONG."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class Stop:
    """One plan's stop signal: set from any thread, read by the planning thread."""

    def __init__(self, deadline: float | None = None) -> None:
        self._asked = threading.Event()
        self.reason: str | None = None
        # time.monotonic() after which the plan stops by itself
        self.deadline = deadline

    def ask(self, reason: str) -> None:
        """Ask the plan to stop; the first reason given is the one it reports."""
        if not self._asked.is_set():
            self.reason = reason
            self._asked.set()

    @property
    def asked(self) -> bool:
        return self._asked.is_set()

    def check(self) -> None:
        """Raise `PlanStopped` once the plan has been asked to stop or is past its deadline."""
        if self.deadline is not None and not self.asked and time.monotonic() > self.deadline:
            self.ask(TOO_LONG)
        if self.asked:
            raise PlanStopped(str(self.reason))


_current: ContextVar[Stop | None] = ContextVar("selecta_plan_stop", default=None)


@contextmanager
def watching(stop: Stop) -> Iterator[Stop]:
    """Plans run inside this block stop when `stop` is asked to."""
    token = _current.set(stop)
    try:
        yield stop
    finally:
        _current.reset(token)


def check() -> None:
    """For the planner, between songs: raise `PlanStopped` if this plan was asked to stop."""
    stop = _current.get()
    if stop is not None:
        stop.check()
