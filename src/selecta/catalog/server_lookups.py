"""Catalogue lookups run by the maintenance service, never by a fleet worker (T-20261125-cf58).

A `catalog.lookup` job reads and writes the database (the shared `catalog_*` tables, every
workspace's links) and stores covers with the server's own storage client. A Modal worker has
neither: it holds only a gateway token and the signed storage URLs the gateway hands it, and it
may reach only the storage hosts (`SELECTA_WORKER_STORAGE_HOSTS`). So lookups are server jobs
(`work.catalogue.SERVER_JOBS`): `selecta maintain` claims them here, the Cloud worker registers no
handler for them (`workers.cloud.handlers_for`), and the autoscaler leaves them out of the
cpu-light pool's work, so a lookup never starts a worker that could not run it.

The hosts a lookup reaches are `ALLOWED_HOSTS`: MusicBrainz's API, the Cover Art Archive and the
archive.org hosts it redirects to. The requests are small JSON and one 500 px cover per release
(`catalog.service`), so running them from the maintenance service costs little egress; nothing
else in the maintenance service reaches them.

The task (`catalog_lookups`, every 15 seconds) starts one bounded run on a thread of its own, as
the harmonic sweep does, so MusicBrainz's one request a second never holds up the leader's other
tasks: it claims and runs lookups until none is waiting or `RUN_BUDGET_S` has passed. Each job
runs with its workspace's own flag answers (`work.cloud_ports.CloudJobFlags`).
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from typing import Any

from sqlalchemy.engine import Engine

from selecta.persistence import new_id
from selecta.scheduling.policy import WorkerCaps
from selecta.work.catalogue import CPU_LIGHT, SERVER_JOBS

log = logging.getLogger(__name__)
TASK_NAME = "catalog_lookups"
EVERY_S = 15.0
RUN_BUDGET_S = 60.0
"""The longest one run keeps claiming; a lookup already started always finishes."""
ALLOWED_HOSTS = (
    "musicbrainz.org",
    "coverartarchive.org",
    "archive.org",
    "*.archive.org",
)
"""Where a lookup's requests go (`catalog.client`, `catalog.service._fetch_cover`)."""


def caps() -> WorkerCaps:
    """The maintenance service as a claimer of lookups only. It is never registered in the
    fleet, so the autoscaler never counts it as a cpu-light worker."""
    return WorkerCaps(pool=CPU_LIGHT, slots=1, job_types=SERVER_JOBS,
                      worker_id=f"maintain-catalog-{new_id()}")


def handler(engine: Engine) -> Callable[..., Any]:
    from selecta.catalog import service

    def run(job, _context) -> dict[str, Any]:
        return service.run_job(engine, job)

    return run


class ServerLookups:
    """The `catalog_lookups` task: one bounded run at a time, on its own thread."""

    def __init__(self, engine: Engine, store: Callable[[], Any], *,
                 clock: Callable[[], float] = time.monotonic,
                 run_budget_s: float = RUN_BUDGET_S) -> None:
        self.engine = engine
        self.store = store  # made on the first run, as the other hosted tasks make theirs
        self.caps = caps()
        self._runner = None
        self.clock = clock
        self.run_budget_s = run_budget_s
        self._thread: threading.Thread | None = None
        self.last: int = 0

    @property
    def runner(self):
        if self._runner is None:
            from selecta.workers.runner import WorkerRunner

            jobs = {job: handler(self.engine) for job in SERVER_JOBS}
            self._runner = WorkerRunner(self.store(), self.caps, jobs)
        return self._runner

    def drain(self) -> int:
        """Claim and run lookups until none is waiting or the budget is spent; how many ran."""
        ran, ends = 0, self.clock() + self.run_budget_s
        while self.clock() < ends:
            if self.runner.run_once() is None:
                break
            ran += 1
        return ran

    def __call__(self, _fence: Any = None) -> object:
        if self._thread is not None and self._thread.is_alive():
            return {"running": True}

        def run() -> None:
            try:
                self.last = self.drain()
            except Exception:  # noqa: BLE001 - the next tick starts another run
                log.exception("Catalogue lookups on the maintenance service failed")

        self._thread = threading.Thread(target=run, name="catalog-lookups", daemon=True)
        self._thread.start()
        return {"started": True, "last": self.last}


def task(engine: Engine, store: Callable[[], Any]):
    from selecta.work.maintenance import Task

    return Task(TASK_NAME, EVERY_S, ServerLookups(engine, store))


__all__ = ["ALLOWED_HOSTS", "EVERY_S", "TASK_NAME", "ServerLookups", "caps", "handler", "task"]
