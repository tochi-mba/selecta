"""The account's harmonic sweep in the background, never on the API (`cloud.harmonic_background`).

`engine_store.harmonic.catch_up` compares an account's measured songs a few seconds at a time.
Harmonic matches used to call it every four seconds while the page was open (`POST
/api/harmonic-matches/sweep`), two seconds of numpy work each time on the API, whose small
instance shares one CPU allowance between every request. With this flag on:

- saving a song's facts marks its account (`mark_due`, in the same write as the facts:
  `engine_store.facts_store.save`, which every Cloud measurement goes through, the cloud
  studio's and a device's alike);
- the maintenance leader's `harmonic_sweep` task (`task`) starts one sweep run at a time in a
  thread of its own, so the leader's other tasks keep their turns: a run visits the marked
  accounts (those not visited yet first, then the longest waiting), gives each at most
  `SLICE_S` of `catch_up` calls, stops after `RUN_S`, and removes an account's mark once
  nothing is left to compare there and no newer mark came in meanwhile;
- the page only reads `GET /api/harmonic-matches/progress`, and the sweep route answers progress
  without comparing anything.

A run is safe beside another (a second maintenance process that just took over, or a page in an
old tab): `catch_up` only marks a song compared inside its own write, under the account's lock.
An account whose `cloud.harmonic_matches` or this flag is off for it is skipped and keeps its mark.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from typing import Any

import sqlalchemy as sa
from sqlalchemy.engine import Connection, Engine

from selecta.engine_store.sweep_due_schema import harmonic_sweep_due

log = logging.getLogger(__name__)

FLAG = "cloud.harmonic_background"
MATCHES_FLAG = "cloud.harmonic_matches"
TASK_NAME = "harmonic_sweep"
EVERY_S = 20.0
"""How often the leader looks for a run to start."""
RUN_S = 8.0
"""The longest one run compares for, across accounts: under half of the leader's time."""
SLICE_S = 4.0
"""One account's share of a run before the next account's turn."""
ACCOUNTS = 25
"""Accounts one run looks at."""
STILL_TRIES = 3
"""`catch_up` calls in a row that compare nothing before an account waits for the next run."""


def on() -> bool:
    from selecta import flags

    return flags.on_if_known(FLAG)


def mark_due(connection: Connection, workspace_id: str | None, now: float) -> None:
    """Note that this account's measured songs changed, inside the caller's write."""
    if not workspace_id:
        return
    from selecta.engine_store import upsert

    upsert(connection, harmonic_sweep_due,
           {"workspace_id": workspace_id, "due_at": now}, keys=["workspace_id"], update=["due_at"])


def due(engine: Engine, limit: int = ACCOUNTS) -> list[tuple[str, float]]:
    """The marked accounts in the order a run visits them."""
    from selecta.persistence import transaction

    order = (sa.case((harmonic_sweep_due.c.visited_at.is_(None), 0), else_=1),
             harmonic_sweep_due.c.visited_at, harmonic_sweep_due.c.due_at)
    with transaction(engine) as connection:
        rows = connection.execute(
            sa.select(harmonic_sweep_due.c.workspace_id, harmonic_sweep_due.c.due_at)
            .order_by(*order).limit(limit)
        ).all()
    return [(str(row[0]), float(row[1])) for row in rows]


def _finished(progress: dict[str, Any]) -> bool:
    return int(progress.get("swept", 0)) + int(progress.get("unreadable", 0)) >= int(
        progress.get("songs", 0))


def sweep_account(
    engine: Engine,
    artifacts: Any,
    workspace_id: str,
    marked_at: float,
    *,
    budget_s: float = SLICE_S,
    clock: Callable[[], float] = time.monotonic,
) -> bool:
    """Compare this account's songs for up to `budget_s`; True when it has nothing left and its
    mark is gone."""
    from selecta.engine_store import EngineStore, harmonic
    from selecta.persistence import transaction

    store = EngineStore(engine, workspace_id)
    began = clock()
    still = 0
    progress: dict[str, Any] = {}
    while True:
        left = budget_s - (clock() - began)
        if left <= 0:
            break
        progress = harmonic.catch_up(store, artifacts, budget_s=min(harmonic.BUDGET_S, left))
        if progress.get("busy") or _finished(progress):
            break
        still = still + 1 if not progress.get("swept_now") else 0
        if still >= STILL_TRIES:
            break
    finished = bool(progress) and not progress.get("busy") and _finished(progress)
    if finished:
        with transaction(engine, workspace_id) as connection:
            connection.execute(harmonic_sweep_due.delete().where(
                harmonic_sweep_due.c.workspace_id == workspace_id,
                harmonic_sweep_due.c.due_at <= marked_at))
    _visited(engine, workspace_id)
    return finished


def _visited(engine: Engine, workspace_id: str) -> None:
    """This account had its turn: the others go first next time."""
    from selecta.persistence import db_now, transaction

    with transaction(engine, workspace_id) as connection:
        connection.execute(harmonic_sweep_due.update().where(
            harmonic_sweep_due.c.workspace_id == workspace_id).values(
            visited_at=db_now(connection)))


def run_once(
    engine: Engine,
    artifacts: Callable[[], Any],
    allowed: Callable[[str], bool],
    *,
    run_s: float = RUN_S,
    slice_s: float = SLICE_S,
    clock: Callable[[], float] = time.monotonic,
) -> dict[str, int]:
    """One run: the marked accounts in turn until `run_s` is spent. Returns what it did."""
    began = clock()
    done = visited = skipped = 0
    store = None
    for workspace_id, marked_at in due(engine):
        left = run_s - (clock() - began)
        if left <= 0:
            break
        try:
            if not allowed(workspace_id):
                skipped += 1
                _visited(engine, workspace_id)
                continue
            store = store or artifacts()
            finished = sweep_account(engine, store, workspace_id, marked_at,
                                     budget_s=min(slice_s, left), clock=clock)
        except Exception:  # noqa: BLE001 - one account's trouble is that account's
            log.exception("The harmonic sweep of one account failed")
            try:
                _visited(engine, workspace_id)
            except Exception:  # noqa: BLE001 - marking it visited is best effort; the sweep goes on
                pass
            continue
        visited += 1
        done += int(finished)
    return {"visited": visited, "finished": done, "skipped": skipped}


class Sweeper:
    """The leader's task: starts a run in its own thread when none is going, and returns."""

    def __init__(self, engine: Engine, artifacts: Callable[[], Any],
                 allowed: Callable[[str], bool]) -> None:
        self.engine = engine
        self.artifacts = artifacts
        self.allowed = allowed
        self._thread: threading.Thread | None = None
        self.last: dict[str, int] | None = None

    def __call__(self, _fence: Any = None) -> object:
        if not on():
            return {"off": True}
        if self._thread is not None and self._thread.is_alive():
            return {"running": True}

        def run() -> None:
            try:
                self.last = run_once(self.engine, self.artifacts, self.allowed)
            except Exception:  # noqa: BLE001 - the next tick starts another run
                log.exception("The background harmonic sweep failed")

        self._thread = threading.Thread(target=run, name="harmonic-sweep", daemon=True)
        self._thread.start()
        return {"started": True, "last": self.last}


def workspace_allows(engine: Engine) -> Callable[[str], bool]:
    """Both flags as the account's owner gets them (rules, plan and build), as the jobs read
    them (`work.cloud_ports.CloudJobFlags`)."""
    from selecta.flags.rules import RulesCache
    from selecta.work.cloud_ports import CloudJobFlags

    decided = CloudJobFlags(engine, RulesCache(engine, max_age=30.0))

    def allowed(workspace_id: str) -> bool:
        return decided.is_on(workspace_id, MATCHES_FLAG) and decided.is_on(workspace_id, FLAG)

    return allowed


def task(engine: Engine, artifacts: Callable[[], Any]):
    """The `harmonic_sweep` maintenance task."""
    from selecta.work.maintenance import Task

    return Task(TASK_NAME, EVERY_S, Sweeper(engine, artifacts, workspace_allows(engine)))


__all__ = [
    "FLAG",
    "TASK_NAME",
    "Sweeper",
    "due",
    "mark_due",
    "on",
    "run_once",
    "sweep_account",
    "task",
]
