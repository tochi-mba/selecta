"""Measure every Cloud API request cheaply, and write the counts to the database once a minute.

`ServiceHealthMiddleware` is a plain ASGI middleware, the outermost one, so it sees every
answer: refusals by the rate limiter and the flag guard included. Per request it reads the clock
twice and calls `Recorder.request` (`observability.service_health`); it never touches the
database. With `admin.service_health` off it passes every request straight through.

It also hears the app's start and stop (the ASGI lifespan): once the app has started, a
`Flusher` thread records this process's start in `service_processes` (the restart counter: every
start is a row, written by the process itself), samples memory every `SAMPLE_S` seconds, and
every `SELECTA_SERVICE_HEALTH_FLUSH_S` seconds (60) upserts the process row and this process's
minute and hour buckets in one transaction. When the app stops cleanly it flushes once more and
stamps `stopped_at`; a process killed for memory never does, which is how the page tells a crash
from a deploy. 0 for the setting writes nothing (the counts stay in memory).

A flush that fails (the database away) keeps the counts and tries again next minute; it is
logged at debug level and never reaches a request.
"""

from __future__ import annotations

import asyncio
import logging
import os
import threading
import time
from typing import Any

from sqlalchemy.engine import Engine

from selecta.observability.service_health import (
    RECORDER,
    Recorder,
    enabled,
    host_name,
    memory_limit,
    sample_memory,
)

log = logging.getLogger(__name__)

FLUSH_ENV = "SELECTA_SERVICE_HEALTH_FLUSH_S"
DEFAULT_FLUSH_S = 60.0
SAMPLE_S = 5.0
STOP_WAIT_S = 5.0
SERVICE = "api"


def _process_id() -> str:
    from selecta.persistence import new_id

    return new_id()


PROCESS_ID = _process_id()
"""This process, for its rows. New on every start, so each start is its own row."""


def flush_every_s() -> float:
    raw = os.environ.get(FLUSH_ENV, "").strip()
    try:
        value = float(raw) if raw else DEFAULT_FLUSH_S
    except ValueError:
        return DEFAULT_FLUSH_S
    return value if value >= 0 else DEFAULT_FLUSH_S


class Flusher:
    """The thread that samples memory and writes this process's counts (module notes)."""

    def __init__(self, engine: Engine, recorder: Recorder = RECORDER, *,
                 every_s: float | None = None, sample_s: float = SAMPLE_S,
                 process_id: str = PROCESS_ID, service: str = SERVICE) -> None:
        self.engine = engine
        self.recorder = recorder
        self.every_s = flush_every_s() if every_s is None else every_s
        self.sample_s = sample_s
        self.process_id = process_id
        self.service = service
        self.started_at: float | None = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()

    def start(self) -> bool:
        """Record the start and begin sampling. False (nothing started) when flushing is off."""
        if self.every_s <= 0 or self._thread is not None:
            return False
        self.started_at = self.recorder.clock()
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="selecta-service-health",
                                        daemon=True)
        self._thread.start()
        return True

    def _run(self) -> None:
        sample_memory(self.recorder)
        self.flush()
        due = time.monotonic() + self.every_s
        while not self._stop.wait(self.sample_s):
            sample_memory(self.recorder)
            if time.monotonic() >= due:
                self.flush()
                due = time.monotonic() + self.every_s

    def stop(self) -> None:
        """Stop sampling, write what is left and say this process stopped cleanly."""
        thread = self._thread
        if thread is None:
            return
        self._stop.set()
        thread.join(STOP_WAIT_S)
        self._thread = None
        self.flush(stopping=True)

    def flush(self, *, stopping: bool = False) -> bool:
        """One write of the process row and every bucket held. True when it reached the
        database."""
        from selecta.observability.health_schema import service_health_buckets, service_processes
        from selecta.persistence import transaction
        from selecta.work.sql import upsert

        with self._lock:
            now = self.recorder.clock()
            rows = self.recorder.rows()
            limit, source = memory_limit()
            latest = _latest_memory(rows)
            gauges: dict[str, Any] = {**self.recorder.gauges(), **latest,
                                      "limit_source": source}
            process = {
                "process_id": self.process_id, "service": self.service, "host": host_name(),
                "started_at": self.started_at if self.started_at is not None else now,
                "last_seen_at": now, "stopped_at": now if stopping else None,
                "memory_limit_bytes": limit, "gauges": gauges,
            }
            try:
                with transaction(self.engine) as conn:
                    upsert(conn, service_processes, process, ("process_id",),
                           ("last_seen_at", "stopped_at", "memory_limit_bytes", "gauges"))
                    for span, start, data in rows:
                        upsert(conn, service_health_buckets,
                               {"process_id": self.process_id, "span": span, "start": start,
                                "data": data, "updated_at": now},
                               ("process_id", "span", "start"), ("data", "updated_at"))
            except Exception:  # noqa: BLE001 - a flush must never take the process down
                log.debug("Couldn't write the service health counts", exc_info=True)
                return False
            self.recorder.written(now)
            return True


def _latest_memory(rows: list[tuple[int, int, dict[str, Any]]]) -> dict[str, Any]:
    minutes = [data for span, _start, data in rows if span == 60]
    memory = minutes[-1]["mem"] if minutes else {}
    return {"memory_bytes": memory.get("ws_last"), "rss_bytes": memory.get("rss_last")}


class ServiceHealthMiddleware:
    """Times every `/api/` request to its first byte (module notes)."""

    def __init__(self, app, *, engine: Engine, recorder: Recorder = RECORDER,
                 flusher: Flusher | None = None) -> None:
        self.app = app
        self.recorder = recorder
        self.flusher = flusher or Flusher(engine, recorder)

    async def __call__(self, scope, receive, send) -> None:
        kind = scope["type"]
        if kind == "lifespan":
            await self._lifespan(scope, receive, send)
            return
        if kind != "http" or not scope["path"].startswith("/api/") or not enabled():
            await self.app(scope, receive, send)
            return
        began = time.perf_counter()
        first: float | None = None
        status = 500

        async def sending(message) -> None:
            nonlocal first, status
            if message["type"] == "http.response.start":
                first = time.perf_counter()
                status = int(message["status"])
            await send(message)

        try:
            await self.app(scope, receive, sending)
        finally:
            template = getattr(scope.get("route"), "path", None) or "unmatched"
            self.recorder.request(f"{scope['method']} {template}", status,
                                  (first if first is not None else time.perf_counter()) - began)

    async def _lifespan(self, scope, receive, send) -> None:
        async def receiving():
            message = await receive()
            if message.get("type") == "lifespan.shutdown":
                await asyncio.to_thread(self.flusher.stop)
            return message

        async def sending(message) -> None:
            if message.get("type") == "lifespan.startup.complete" and enabled():
                self.flusher.start()
            await send(message)

        await self.app(scope, receiving, sending)


__all__ = ["FLUSH_ENV", "Flusher", "PROCESS_ID", "ServiceHealthMiddleware", "flush_every_s"]
