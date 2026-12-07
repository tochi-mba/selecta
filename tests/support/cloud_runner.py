"""Helpers that test_cloud_runner.py shares with other test files.

They moved here so no test file imports another (T-20261207-43cf).
"""

from __future__ import annotations

import threading
from collections import Counter

import pytest

from selecta import jobs as engine_jobs
from selecta.workers.context import (
    JobContext,
)
from support.cloud_jobs import make_store

WAIT = 10.0


def wait_for(condition, timeout: float = WAIT) -> None:
    pause = threading.Event()
    for _ in range(int(timeout / 0.005)):
        if condition():
            return
        pause.wait(0.005)
    raise AssertionError("The condition never came true.")


class Spy:
    """The real store, counting calls and failing the ones a test names (once each)."""

    def __init__(self, store):
        self.store = store
        self.calls: Counter = Counter()
        self.failures: dict[str, BaseException] = {}

    def __getattr__(self, name):
        value = getattr(self.store, name)
        if not callable(value):
            return value

        def call(*args, **kwargs):
            self.calls[name] += 1
            problem = self.failures.pop(name, None)
            if problem is not None:
                raise problem
            return value(*args, **kwargs)

        return call


@pytest.fixture(name="store")
def fixture_store(cloud_engine):
    return make_store(cloud_engine)


def until_stopped(ctx: JobContext) -> None:
    """A long engine step: calls `selecta.jobs.check_in()` until something stops it."""
    for _ in range(int(WAIT / 0.005)):
        engine_jobs.check_in()
        threading.Event().wait(0.005)
    raise AssertionError("The attempt was never stopped.")
