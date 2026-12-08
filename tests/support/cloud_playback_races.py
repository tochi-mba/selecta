"""Helpers that test_cloud_playback_races.py shares with other test files.

They moved here so no test file imports another (T-20261207-43cf).
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Any


def _race(count: int, work: Callable[[int], Any]) -> list[Any]:
    """Run `work(0)`..`work(count - 1)` on their own threads, all let go at the same moment."""
    barrier = threading.Barrier(count)
    results: list[Any] = [None] * count
    errors: list[BaseException] = []

    def run(index: int) -> None:
        try:
            barrier.wait(timeout=60)
            results[index] = work(index)
        except BaseException as problem:  # noqa: BLE001 - reported once every thread is done
            errors.append(problem)

    threads = [threading.Thread(target=run, args=(index,)) for index in range(count)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=180)
    assert not errors, errors
    return results
