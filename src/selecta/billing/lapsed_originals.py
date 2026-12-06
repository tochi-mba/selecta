"""Uploaded songs of a lapsed account that stays over its storage limit (T-20261129-ef04).

docs/saas/05-storage-uploads-playback.md section 5.4 and 12-security-privacy-legal.md section
12.4: a plan change never deletes music, but an account on Free whose uploads stay over Free's
limit for 12 months is warned 60, 30 and 7 days before, and then its uploaded songs are deleted
through the normal deletion (a song tombstone each: hidden at once, its bytes given back, the
copy kept for the 30-day recovery window, then purged by the storage drain).

- **Who**: `quota_state` rows in `over_quota_read_only` on the Free plan; the period starts at
  `over_since`. Freeing space or choosing a plan that fits ends the period (`over_since` goes
  back to None), and a new period starts the year again.
- **Warnings**: the first (60 days) goes once the period is `FIRST_WARNING_S` old. The deletion
  day is then that warning's time plus 60 days, never earlier than a year from `over_since`, so
  an account the job reaches late still gets all three warnings, 60, 30 and 7 days ahead. Each
  warning sent, or refused for good by the provider, is an audit row
  (`storage.lapsed_warning`, with `over_since` and the deletion day), which lasts two years and
  is the job's only memory. An owner with no verified address gets no warning, so nothing of
  theirs is deleted.
- **Deletion**: on the deletion day, once the 7-day warning was recorded at least 7 days
  before, every live upload is tombstoned and the deletion is audited (`storage.lapsed_deleted`).

It runs once an hour on the maintenance leader (`maintain.py`, task `lapsed_originals`, beside
the `emails` task whose sender it uses). It warns and deletes only while
`billing.lapsed_originals` is on, which ships off: off, the run is dry, sends and deletes
nothing, and only counts the accounts it would warn and the songs it would delete.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

import sqlalchemy as sa
from sqlalchemy.engine import Connection, Engine

from selecta import flags
from selecta.authz import audit
from selecta.authz.schema import audit_events
from selecta.notify import templates
from selecta.notify.emails import owner_address
from selecta.notify.mail import EmailError, Sender
from selecta.persistence import db_now, transaction
from selecta.storage.deletion import DeletionKind, tombstone
from selecta.storage.schema import assets
from selecta.usage import quota
from selecta.usage.schema import quota_state

log = logging.getLogger(__name__)

FLAG = "billing.lapsed_originals"
TASK_NAME = "lapsed_originals"
EVERY_S = 3600.0
DAY_S = 86_400.0
KEEP_S = 365 * DAY_S
WARN_DAYS = (60, 30, 7)
FIRST_WARNING_S = KEEP_S - WARN_DAYS[0] * DAY_S
WARNED = "storage.lapsed_warning"
DELETED = "storage.lapsed_deleted"


@dataclass
class Run:
    dry_run: bool
    warned: int = 0
    deleted_songs: int = 0
    accounts: list[str] = field(default_factory=list)
    """Accounts whose songs were (or, dry, would be) deleted this run."""
    would_warn: int = 0


class _Release:
    """The storage deletion port over the quota ledger: a tombstone gives its bytes back here."""

    @staticmethod
    def release_committed(conn: Connection, workspace_id: str, size: int, ref: str) -> None:
        quota.release_deleted(conn, workspace_id, size, ref=ref)


def lapsed(conn: Connection, now: float) -> list[tuple[str, float]]:
    """(workspace, over_since) for Free accounts over their limit long enough to warn."""
    rows = conn.execute(sa.select(quota_state.c.workspace_id, quota_state.c.over_since).where(
        quota_state.c.state == "over_quota_read_only", quota_state.c.plan_id == "free",
        quota_state.c.over_since.is_not(None),
        quota_state.c.over_since <= now - FIRST_WARNING_S)).all()
    return [(row.workspace_id, float(row.over_since)) for row in rows]


def warnings(conn: Connection, workspace_id: str, over_since: float) -> dict[int, float]:
    """The warnings recorded for this period over the limit: days ahead to when it was sent."""
    rows = conn.execute(sa.select(audit_events.c.created_at, audit_events.c.metadata).where(
        audit_events.c.action == WARNED, audit_events.c.workspace_id == workspace_id)).all()
    found: dict[int, float] = {}
    for row in rows:
        said: Mapping = row.metadata or {}
        if int(said.get("over_since") or 0) == int(over_since) and said.get("days"):
            found.setdefault(int(said["days"]), float(row.created_at))
    return found


def deletion_day(over_since: float, sent: Mapping[int, float]) -> float:
    """A year from `over_since`, or 60 days from the first warning when that is later."""
    first = sent.get(WARN_DAYS[0])
    return max(over_since + KEEP_S, (first + WARN_DAYS[0] * DAY_S) if first else 0.0)


def _live_songs(conn: Connection, workspace_id: str) -> list[str]:
    return list(conn.execute(sa.select(assets.c.id).where(
        assets.c.workspace_id == workspace_id, assets.c.deleted_at.is_(None))
        .order_by(assets.c.created_at, assets.c.id)).scalars())


class LapsedOriginals:
    def __init__(self, engine: Engine, sender: Sender | None, site_url: str = "", *,
                 dry_run: Callable[[], bool] | None = None) -> None:
        self.engine = engine
        self.sender = sender
        self.site_url = site_url
        self.dry_run = dry_run or (lambda: not flags.on_if_known(FLAG))

    def __call__(self, _fence: object = None, *, now: float | None = None) -> Run:
        run = Run(dry_run=self.dry_run())
        with transaction(self.engine) as conn:
            moment = db_now(conn) if now is None else now
            found = lapsed(conn, moment)
        for workspace_id, over_since in found:
            self._one(run, workspace_id, over_since, moment)
        if found:
            log.info("Lapsed accounts over their limit: %d checked, %d warned, %d songs deleted"
                     " from %d accounts%s.", len(found), run.warned or run.would_warn,
                     run.deleted_songs, len(run.accounts),
                     " (dry run: billing.lapsed_originals is off)" if run.dry_run else "")
        return run

    def _one(self, run: Run, workspace_id: str, over_since: float, now: float) -> None:
        with transaction(self.engine, workspace_id) as conn:
            sent = warnings(conn, workspace_id, over_since)
            to = owner_address(conn, workspace_id)
        if not sent:
            # the first warning is always the 60-day one, and sets the deletion day
            due: int | None = WARN_DAYS[0] if to is not None else None
            day = deletion_day(over_since, {WARN_DAYS[0]: now})
        else:
            day = deletion_day(over_since, sent)
            # the nearest warning now due that is nearer than any sent; one passed is not sent late
            passed = [days for days in WARN_DAYS
                      if now >= day - days * DAY_S and days < min(sent)]
            due = min(passed) if passed and to is not None else None
        if run.dry_run:
            run.would_warn += due is not None
            if now >= over_since + KEEP_S:
                self._delete(run, workspace_id, over_since, day)  # counts only
            return
        if due is not None:
            self._warn(run, workspace_id, over_since, to or "", due, day)
            return
        seven = sent.get(WARN_DAYS[-1])
        if now < day or seven is None or now < seven + WARN_DAYS[-1] * DAY_S:
            return
        self._delete(run, workspace_id, over_since, day)

    def _warn(self, run: Run, workspace_id: str, over_since: float, to: str, days: int,
              day: float) -> None:
        if self.sender is None:
            return
        message = templates.storage_deletion_warning(
            to=to, key=f"storage_deletion_warning:{workspace_id}:{int(over_since)}:{days}",
            days_left=days, delete_on=day, site_url=self.site_url)
        outcome = "sent"
        try:
            self.sender.send(message)
        except EmailError as error:
            if error.retry:
                log.warning("Storage deletion warning deferred: %s", error)
                return
            outcome = "refused"
        with transaction(self.engine, workspace_id) as conn:
            audit.record(conn, action=WARNED, result=audit.AuditResult.SUCCESS,
                         resource_type="workspace", resource_id=workspace_id,
                         workspace_id=workspace_id,
                         metadata={"days": days, "over_since": int(over_since),
                                   "delete_on": int(day), "outcome": outcome})
        run.warned += 1

    def _delete(self, run: Run, workspace_id: str, over_since: float, day: float) -> None:
        with transaction(self.engine, workspace_id) as conn:
            songs = _live_songs(conn, workspace_id)
            if not songs:
                return
            run.accounts.append(workspace_id)
            run.deleted_songs += len(songs)
            if run.dry_run:
                return
            from selecta.business import crates

            stamp = int(db_now(conn))
            for asset_id in songs:  # as the member's own Delete does (routes/cloud_assets.py)
                if tombstone(conn, workspace_id, DeletionKind.SONG, asset_id,
                             quota=_Release()).created:
                    crates.tombstone_song(conn, workspace_id, asset_id, now=stamp)
            audit.record(conn, action=DELETED, result=audit.AuditResult.SUCCESS,
                         resource_type="workspace", resource_id=workspace_id,
                         workspace_id=workspace_id,
                         metadata={"songs": len(songs), "over_since": int(over_since),
                                   "delete_on": int(day)})


def task(engine: Engine, env: Mapping[str, str], sender: Sender):
    """The maintenance leader's `lapsed_originals` task."""
    from selecta.notify.emails import SITE_URL_ENV
    from selecta.work.maintenance import Task

    job = LapsedOriginals(engine, sender, env.get(SITE_URL_ENV, "").strip())
    return Task(TASK_NAME, EVERY_S, lambda fence: job(fence))


__all__ = ["DELETED", "FLAG", "KEEP_S", "LapsedOriginals", "Run", "TASK_NAME", "WARNED",
           "WARN_DAYS", "deletion_day", "lapsed", "task", "warnings"]
