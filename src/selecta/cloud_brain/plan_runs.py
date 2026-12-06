"""One mix plan at a time for each account, and none outlives the browser that asked for it
(`cloud.one_plan_at_a_time`).

A plan of a big library is tens of seconds of CPU on the Cloud API's half CPU, and every other
request slows while it runs. The browser gives up on a plan after `PLAN_MOST_S`
(`web/src/cloud/accountOrder.ts`, ORDER_WITHIN_MS) and "try again" asks for another, but the server
kept planning the first, so each retry added a plan beside the others (staging, 2026-12-01,
T-20261201-beac). With the flag on, `one_at_a_time`:

- asks the plan the account already has running to stop when a new one starts. The newest ask
  wins, as a second press means the first plan is no longer wanted; the stopped plan answers 409
  `plan_replaced` if its browser still waits;
- stops a plan `PLAN_MOST_S` after it started, when its browser has given up on it. It answers
  503 `planning_too_long`, which is counted as the server's failure;
- runs `PLANS_AT_ONCE` plans at a time in the process, whoever asks: a plan from another account
  waits its turn (still stopped if it is replaced or its browser gives up while it waits). Two
  big plans side by side on half a CPU each take twice as long, so both missed the browser's
  wait, and every other request slowed for both (T-20261201-beac).

The planner stops between songs (`planner_core.stop`), within one song's work. A plan is not
stopped the moment its browser closes: Starlette's `request.is_disconnected()` never sees a client
leave behind the API's `@app.middleware("http")` layers (tried 2026-12-01), so the time limit
stands in for it. "Running" is per API process; the Cloud API runs one (WEB_CONCURRENCY=1 on one
Render instance), so that is per account today.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager

from fastapi import HTTPException

from selecta.planner_core import stop as plan_stop

FLAG = "cloud.one_plan_at_a_time"
PLAN_MOST_S = 45.0
"""As long as the browser waits for a plan (ORDER_WITHIN_MS; test_plan_runs keeps them equal)."""

PLANS_AT_ONCE = 1
"""Plans the process runs at a time; the rest wait their turn (the API has half a CPU)."""
WAIT_SLICE_S = 0.1
"""How often a waiting plan looks whether it was replaced or its browser gave up."""

_lock = threading.Lock()
_running: dict[str, plan_stop.Stop] = {}
_turns = threading.BoundedSemaphore(PLANS_AT_ONCE)


def _wait_for_a_turn(stop: plan_stop.Stop) -> None:
    """Wait until no other plan holds the process's turn. `stop.check()` raises `PlanStopped`
    once this plan is replaced or past its deadline, so a waiting plan ends as a running one
    would."""
    while not _turns.acquire(timeout=WAIT_SLICE_S):
        stop.check()


@contextmanager
def one_at_a_time(account: str, most_s: float = PLAN_MOST_S) -> Iterator[plan_stop.Stop | None]:
    """Run the plan inside this block as the account's only one. Enter it on the planning thread.

    Raises HTTPException 409 `plan_replaced` when a newer plan for the account replaced this one,
    and 503 `planning_too_long` when it ran past `most_s`."""
    from selecta import flags

    if not flags.on(FLAG):
        yield None
        return
    stop = plan_stop.Stop(deadline=time.monotonic() + most_s)
    with _lock:
        earlier = _running.get(account)
        _running[account] = stop
    if earlier is not None:
        earlier.ask(plan_stop.REPLACED)
    turn = False
    try:
        _wait_for_a_turn(stop)
        turn = True
        stop.check()  # replaced or out of time in the moment its turn came
        with plan_stop.watching(stop):
            yield stop
    except plan_stop.PlanStopped as stopped:
        raise _answer(stopped.reason) from None
    finally:
        if turn:
            _turns.release()
        with _lock:
            if _running.get(account) is stop:
                del _running[account]


def running(account: str) -> bool:
    """Whether the account has a plan running in this process (for tests and the staff console)."""
    with _lock:
        return account in _running


def _answer(reason: str) -> HTTPException:
    if reason == plan_stop.REPLACED:
        return HTTPException(
            status_code=409,
            detail={
                "code": "plan_replaced",
                "message": "A newer request is planning this mix, so this one stopped.",
            },
        )
    return HTTPException(
        status_code=503,
        detail={
            "code": "planning_too_long",
            "message": "This mix took too long to plan. Try again, or plan a shorter mix.",
        },
    )
