"""Metrics only the maintenance leader can see, as `selecta maintain` tasks (SC-0410-02).

- `queue_metrics` (15 s): the age of the oldest queued job in each lane
  (`selecta_oldest_queued_seconds`), 0 when a lane is empty so the series never goes absent.
- `queue_watch` (1 min): `work.queue_health.watch`, a `work.queue_stuck` alert for a pool whose
  oldest queued job has waited over 15 minutes.
- `lost_jobs` (10 min): `audit.invariants.lost_jobs` over the job tables; each violation not seen
  before counts once on `selecta_invariant_violations_total{invariant="accepted_job_lost"}`.
- `backup_freshness` (10 min): when the nightly dump script last wrote `LATEST` in the backup
  bucket (`selecta_backup_last_success_timestamp_seconds`). It needs a read-only key for that
  bucket; without one the task is off and `selecta maintain` names the settings. A bucket with
  no `LATEST` has never been backed up, so the gauge reads 0 and the staleness alert fires.
  It also sets how old a backup may be in this environment (`selecta_backup_max_age_seconds`,
  `BACKUP_MAX_AGE_S`), which the alert compares against: staging's backups run on weekdays only
  while it sleeps at weekends (infra/backup/render-cron.yaml), so its newest dump is about 72
  hours old every Monday (T-20261204-4c8b).
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from email.utils import parsedate_to_datetime
from typing import Any

import sqlalchemy as sa
from sqlalchemy.engine import Engine

from selecta import persistence
from selecta.observability import metrics
from selecta.scheduling.policy import LANES
from selecta.storage.objects import R2NotFound
from selecta.work import queue_health
from selecta.work.model import JobState
from selecta.work.schema import jobs

BACKUP_ENV = (
    "SELECTA_BACKUP_S3_ENDPOINT", "SELECTA_BACKUP_BUCKET",
    "SELECTA_BACKUP_ACCESS_KEY_ID", "SELECTA_BACKUP_SECRET_ACCESS_KEY",
)
LATEST = "LATEST"

log = logging.getLogger(__name__)


def oldest_queued(engine: Engine) -> dict[str, float]:
    """Seconds the oldest queued job of each lane has waited, and set the gauges."""
    with persistence.transaction(engine) as conn:
        now = persistence.db_now(conn)
        rows = conn.execute(
            sa.select(jobs.c.lane,
                      sa.func.min(sa.func.coalesce(jobs.c.queued_at, jobs.c.created_at)))
            .where(jobs.c.state == JobState.QUEUED.value)
            .group_by(jobs.c.lane)
        ).all()
    found = {str(lane): 0.0 for lane in LANES}
    for lane, since in rows:
        found[str(lane)] = max(now - float(since), 0.0)
    for lane, age in found.items():
        metrics.set_gauge("selecta_oldest_queued_seconds", age, lane=lane)
    return found


class LostJobs:
    """Counts each lost-job violation once, however many sweeps see it."""

    def __init__(self, engine: Engine) -> None:
        self.engine = engine
        self.seen: set[str] = set()

    def __call__(self, _fence=None) -> int:
        from selecta.audit.invariants import lost_jobs

        with persistence.transaction(self.engine) as conn:
            found = {item.detail for item in lost_jobs(conn)}
        new = found - self.seen
        self.seen = found  # a fixed one that comes back is counted again
        if new:
            metrics.add("selecta_invariant_violations_total", len(new),
                        invariant="accepted_job_lost")
        return len(new)


def latest_backup(head: Callable[[str, str], Any], bucket: str) -> float:
    """When the dump script last wrote `LATEST`, as epoch seconds, and set the gauge.

    No `LATEST` means no dump has ever finished: the gauge reads 0 so the staleness alert
    fires, and the log says so in one line rather than a traceback every run.
    """
    try:
        stamp = parsedate_to_datetime(str(head(bucket, LATEST).last_modified)).timestamp()
    except R2NotFound:
        log.warning("No backup has been written to %s yet: %s is missing", bucket, LATEST)
        stamp = 0.0
    metrics.set_gauge("selecta_backup_last_success_timestamp_seconds", stamp)
    return stamp


BACKUP_MAX_AGE_S = {"production": 26 * 3600.0, "staging": 75 * 3600.0}
"""How old the newest dump may be before the backup alert fires, by `SELECTA_ENV`. Production
dumps nightly (02:15 UTC), so 26 hours is one missed night. Staging dumps on weekdays at 12:15
UTC: Friday's dump is 72 hours old at Monday's, so 75 hours is one missed weekday or weekend."""


def backup_max_age(environment: str) -> float:
    """The age `environment`'s newest dump may reach (production's for any other name), set
    as the gauge the alert reads."""
    allowed = BACKUP_MAX_AGE_S.get(environment.strip(), BACKUP_MAX_AGE_S["production"])
    metrics.set_gauge("selecta_backup_max_age_seconds", allowed)
    return allowed


def backup_client(env: Mapping[str, str]):
    from selecta.storage.r2 import R2Client
    from selecta.storage.sigv4 import Credentials

    endpoint, _bucket, key_id, secret = (env[name].strip() for name in BACKUP_ENV)
    return R2Client("", Credentials(key_id, secret), endpoint=endpoint)


def tasks(engine: Engine, env: Mapping[str, str]) -> tuple[list, dict[str, str]]:
    """The leader's metric tasks, and the ones left off with the reason."""
    from selecta.work.maintenance import Task

    made = [
        Task("queue_metrics", 15.0, lambda _fence: oldest_queued(engine)),
        Task("lost_jobs", 600.0, LostJobs(engine)),
        # queued work nobody picks up raises an operator alert (work.queue_health)
        Task("queue_watch", queue_health.WATCH_EVERY_S,
             lambda _fence: queue_health.watch(engine)),
    ]
    if not all(env.get(name, "").strip() for name in BACKUP_ENV):
        return made, {"backup_freshness": "set " + ", ".join(BACKUP_ENV)}
    bucket = env["SELECTA_BACKUP_BUCKET"].strip()

    def freshness(_fence) -> float:
        backup_max_age(env.get("SELECTA_ENV", "") or "production")
        client = backup_client(env)
        try:
            return latest_backup(client.head_object, bucket)
        finally:
            client.close()

    made.append(Task("backup_freshness", 600.0, freshness))
    return made, {}


__all__ = [
    "BACKUP_ENV", "BACKUP_MAX_AGE_S", "LostJobs", "backup_client", "backup_max_age",
    "latest_backup", "oldest_queued", "tasks",
]
