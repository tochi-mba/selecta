"""Run ``python -m selecta.workers.cloud`` for a Cloud worker of one pool.

`SELECTA_WORKER_POOL` picks the pool (default cpu-light); the worker registers only the handlers
whose catalogue pool matches: play.proxy and upload.check on cpu-light, analyse.song and
seam.render on cpu-heavy, export.render on export, stems.window on gpu.

A worker started per demand (a Modal function call, `infra/modal/selecta_workers.py`) is billed
while it runs, so it leaves by itself and nothing has to stop it:

- `SELECTA_WORKER_IDLE_EXIT_S`: it ends after this long with nothing to claim. Unset or 0, it
  serves until stopped (a worker on a developer's machine).
- `SELECTA_WORKER_MAX_LIFE_S`: how long its host lets it run (Modal's function timeout). It
  stops claiming early enough that its longest job (the catalogue's `max_run_s`) still ends
  inside that time. A worker that is cut off anyway loses nothing: its lease runs out, the
  reaper puts the job back in line, and the fencing token refuses a late result.
- the gateway answers a draining worker's claim with `stop` (the autoscaler dismissed it, or
  staff hold it): it ends after the job in hand.
"""

from __future__ import annotations

import os
import shutil
import signal
import threading
from pathlib import Path

from selecta.observability import errors, metrics, tracing
from selecta.scheduling.policy import WorkerCaps
from selecta.work.catalogue import SERVER_JOBS, lookup
from selecta.workers.audio_handlers import handlers
from selecta.workers.remote import RemoteWorkerClient
from selecta.workers.runner import WorkerRunner

IDLE_POLL_S = 2.0
"""How long an idle Cloud worker waits between claims. Every poll is a request to the gateway
(the runner's own 0.5 s suits a worker beside its database); a job waits at most this long
more to start (T-20261129-6848)."""
LIFE_MARGIN_S = 120.0
"""Kept free at the end of the worker's life for the last job's uploads and its release."""
MIN_CLAIM_S = 60.0


ENGINE_JOBS = ("analyse.song", "seam.render", "studio.session", "export.render", "stems.window")
"""The jobs `workers.engine_handlers` does. Importing that module loads the analysis pipeline
(torch, librosa, scipy): 291 MB and 9.9 s against 60 MB and 1.2 s for the handlers a cpu-light
worker uses (measured on Windows, 2026-11-30). A worker is billed from its first second and a
song waits to play while its proxy worker starts, so a pool with none of these jobs never
imports it. `tests/test_cloud_worker_import_weight.py` holds this list to the module."""


def handlers_for(pool: str, ffmpeg: str) -> dict:
    """The handlers a Cloud worker of `pool` registers; never a server job (`SERVER_JOBS`)."""
    every = dict(handlers(ffmpeg=ffmpeg))
    if any(lookup(name).pool == pool for name in ENGINE_JOBS):
        from selecta.workers import engine_handlers

        every.update(engine_handlers.handlers(ffmpeg=ffmpeg))
    return {name: handler for name, handler in every.items()
            if lookup(name).pool == pool and name not in SERVER_JOBS}


def _seconds(name: str) -> float | None:
    """A positive number of seconds from the environment, or None (unset, 0 or not a number)."""
    try:
        value = float(os.environ.get(name, "") or 0)
    except ValueError:
        return None
    return value if value > 0 else None


def claim_window(registry: dict, life_s: float | None) -> float | None:
    """How long a worker with `life_s` to live may keep claiming these job types."""
    if life_s is None:
        return None
    longest = max(lookup(name).max_run_s for name in registry)
    return max(life_s - longest - LIFE_MARGIN_S, MIN_CLAIM_S)


def main() -> None:
    gateway = os.environ["SELECTA_WORKER_GATEWAY_URL"]
    token = os.environ["SELECTA_WORKER_BOOTSTRAP_TOKEN"]
    ffmpeg = shutil.which(os.environ.get("SELECTA_FFMPEG", "ffmpeg"))
    if ffmpeg is None:
        raise RuntimeError("Install ffmpeg before starting the Cloud worker.")
    pool = os.environ.get("SELECTA_WORKER_POOL", "cpu-light")
    registry = handlers_for(pool, ffmpeg)
    if not registry:
        raise RuntimeError(f"This worker has no handlers for the {pool} pool.")
    tracing.configure_from_environment("worker")
    errors.configure_from_environment("worker")
    metrics.configure_from_environment("worker")
    caps = WorkerCaps(
        pool=pool,
        slots=1,
        job_types=frozenset(registry),
        engine_version=int(os.environ.get("SELECTA_WORKER_ENGINE_VERSION", "1")),
        scratch_mb=int(os.environ.get("SELECTA_WORKER_SCRATCH_MB", "4096")),
    )
    stop = threading.Event()
    # Finish the current leased attempt, then stop claiming new work.
    try:
        signal.signal(signal.SIGINT, lambda *_: stop.set())
        signal.signal(signal.SIGTERM, lambda *_: stop.set())
    except ValueError:  # not the main thread (a host that runs the body elsewhere)
        pass
    client = RemoteWorkerClient.register(
        gateway,
        caps,
        bootstrap_token=token,
        storage_hosts=tuple(
            filter(
                None,
                (
                    part.strip()
                    for part in os.environ.get("SELECTA_WORKER_STORAGE_HOSTS", "").split(",")
                ),
            )
        ),
    )
    client.dismissed = stop  # a `stop` from the gateway ends the loop after the job in hand
    try:
        scratch = os.environ.get("SELECTA_WORKER_SCRATCH_ROOT")
        WorkerRunner(
            client, client.caps, registry, scratch_root=Path(scratch) if scratch else None,
            idle_s=IDLE_POLL_S,
        ).serve(
            stop,
            idle_exit_s=_seconds("SELECTA_WORKER_IDLE_EXIT_S"),
            claim_for_s=claim_window(registry, _seconds("SELECTA_WORKER_MAX_LIFE_S")),
        )
    finally:
        client.close()


if __name__ == "__main__":
    main()
