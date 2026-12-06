"""The maintenance leader's autoscaling tick, and the launchers that carry it out (SC-0396-03).

`selecta.work.autoscale` only decides. Every `TICK_S` the leader reads each pool's state from the
database (outstanding work, the p95 wait of queued jobs, live workers, whether anyone is
listening), asks the launcher whether the primary launch has capacity, decides, records any alerts
and tells the launcher the new size. The day's spend is estimated from the sizes the leader set
(`SpendMeter`); it restarts at zero when leadership moves, so the provider's own spend limit stays
the hard stop.

`Launcher` is the interface. `modal_launcher.ModalLauncher` carries a decision out on Modal by
starting one function call per missing worker (a Modal function's body, the worker loop, runs
only for a call; warm containers run nothing). It never stops a worker: workers leave when their
pool has been idle, and when a spend ceiling or a staff request holds a pool below what is
running, `dismiss_surplus` marks the newest workers draining and the gateway tells each to stop
at its next claim, after the job in hand. It does nothing unless configured: without
`SELECTA_MODAL_APP`, `SELECTA_MODAL_TOKEN_ID` and `SELECTA_MODAL_TOKEN_SECRET` the task isn't
registered and `selecta maintain` logs why. It also says why, once at start, when the Modal
client isn't installed (the `autoscale` extra, which only the service image has). The
`cloud.autoscale` flag turns the tick off at run time.

A pool this build may not run (`modal_launcher.blocked_pools`: the gpu pool until the licence
register allows Demucs) is left out of the tick altogether: no decision, no alert, no log line
each pass. A pool that can't be scaled is reported once, with the provider's reason, and again
only when the reason changes or it works again.
"""

from __future__ import annotations

import dataclasses
import logging
import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

import sqlalchemy as sa
from sqlalchemy.engine import Connection, Engine

from selecta import persistence
from selecta.observability import metrics
from selecta.work.autoscale import (
    ALERT_SPEND,
    Decision,
    Launch,
    PoolConfig,
    PoolState,
    decide,
    load_pools,
    outstanding_work_seconds,
)
from selecta.work.catalogue import SERVER_JOBS
from selecta.work.modal_launcher import (
    MODAL_ENV,
    MODAL_ENVIRONMENT,
    MODAL_FUNCTIONS,
    ModalLauncher,
    blocked_pools,
)
from selecta.work.model import JobState
from selecta.work.schema import jobs, workers

FLAG = "cloud.autoscale"
TICK_S = 30.0
LIVE_WORKER_S = 60.0
"""A worker seen within this long counts as running."""
LISTENING_S = 120.0
POOLS_FILE = Path(__file__).resolve().parents[3] / "infra" / "workers" / "pools.json"
log = logging.getLogger(__name__)


class Launcher(Protocol):
    def has_capacity(self, pool: str, launch: Launch) -> bool:
        """False when the provider says it can't start this launch now (no GPUs)."""
        ...

    def scale(
        self, pool: str, workers: int, launch: Launch, *, fallback: bool, live: int = 0
    ) -> None:
        """Have `workers` workers of this launch for the pool; `live` are registered now."""
        ...


@dataclass
class SpendMeter:
    """The day's estimated spend per pool, from the sizes this leader set."""

    day: int = -1
    spent: dict[str, float] = field(default_factory=dict)
    last: dict[str, tuple[float, float]] = field(default_factory=dict)
    """Pool -> (when it was last sized, its cost per hour then)."""

    def charge(self, pool: str, now: float) -> float:
        today = int(now // 86_400)
        if today != self.day:
            self.day, self.spent = today, {}
        since, per_hour = self.last.get(pool, (now, 0.0))
        self.spent[pool] = self.spent.get(pool, 0.0) + per_hour * max(now - since, 0.0) / 3_600
        self.last[pool] = (max(now, since), per_hour)  # charged up to now; a failed scale skips set
        return self.spent[pool]

    def set(self, pool: str, now: float, workers: int, launch: Launch) -> None:
        self.last[pool] = (now, workers * launch.cost_per_hour_usd)


def p95_wait_seconds(conn: Connection, now: float) -> dict[str, float]:
    """The 95th percentile age of each pool's queued jobs."""
    rows = conn.execute(
        sa.select(jobs.c.pool, sa.func.coalesce(jobs.c.queued_at, jobs.c.created_at)).where(
            jobs.c.state == JobState.QUEUED.value,
            jobs.c.type.not_in(SERVER_JOBS),  # no fleet worker runs these (catalogue.SERVER_JOBS)
        )
    ).all()
    ages: dict[str, list[float]] = {}
    for pool, since in rows:
        ages.setdefault(pool, []).append(max(now - float(since), 0.0))
    found = {}
    for pool, values in ages.items():
        values.sort()
        found[pool] = values[min(len(values) - 1, int(0.95 * len(values)))]
    return found


def live_workers(conn: Connection, now: float) -> dict[str, int]:
    rows = conn.execute(
        sa.select(workers.c.pool, sa.func.count())
        .where(workers.c.last_seen_at >= now - LIVE_WORKER_S, workers.c.draining.is_(False))
        .group_by(workers.c.pool)
    ).all()
    return {pool: int(count) for pool, count in rows}


def dismiss_surplus(conn: Connection, pool: str, keep: int, now: float) -> list[str]:
    """Mark this pool's newest live workers beyond `keep` as draining. Returns their ids.

    The gateway answers a draining worker's next claim with `stop` (`gateway_api`): it finishes
    the job in hand, claims nothing more and its process ends. Nothing is killed."""
    ids = conn.execute(
        sa.select(workers.c.id)
        .where(
            workers.c.pool == pool,
            workers.c.last_seen_at >= now - LIVE_WORKER_S,
            workers.c.draining.is_(False),
        )
        .order_by(workers.c.registered_at.desc(), workers.c.id)
    ).scalars().all()
    surplus = list(ids[: max(len(ids) - max(keep, 0), 0)])
    if surplus:
        conn.execute(workers.update().where(workers.c.id.in_(surplus)).values(draining=True))
    return surplus


def someone_listening(conn: Connection, now: float) -> bool:
    """Whether anyone is listening whose mix a Cloud worker could be asked to work on: a
    session playing or just paused, in a workspace with songs in its cloud library.

    A listener whose music is all on their own devices never sends a worker anything, so
    they keep none warm. On staging 2026-11-29 one such tab left playing held a 4 CPU
    worker up with an empty queue, restarted every time it left for being idle."""
    from selecta.playback.schema import playback_sessions
    from selecta.storage.schema import assets

    return (
        conn.execute(
            sa.select(sa.literal(1))
            .select_from(playback_sessions)
            .where(
                playback_sessions.c.state.in_(("playing", "paused")),
                playback_sessions.c.updated_at >= now - LISTENING_S,
                sa.exists().where(assets.c.workspace_id == playback_sessions.c.workspace_id),
            )
            .limit(1)
        ).first()
        is not None
    )


def tick(
    engine: Engine,
    pools: Mapping[str, PoolConfig],
    launcher: Launcher,
    meter: SpendMeter,
    now: float | None = None,
    said: dict[str, str] | None = None,
) -> list[Decision]:
    """One autoscaling pass over every pool: decide, record alerts, then scale.

    `said` remembers, between passes, why each pool last failed to scale, so a failure is logged
    once (a warning with the reason) and again only when the reason changes or the pool works.
    When a spend ceiling or a staff request holds a pool below its live workers, the surplus is
    dismissed (`dismiss_surplus`); demand falling away dismisses nobody, idle workers leave.

    A staff request from the console's Workers page (`admin.state.scale_requests`: one worker for
    a test hour, or none) replaces the decided size until it expires. After scaling, the pass
    reports `health.modal` (1 when every scale call worked) and each pool's size, so the console
    can tell that the autoscaler is running without ever seeing its token."""
    from selecta.admin import alerts, read_models
    from selecta.admin import state as admin_state

    with persistence.transaction(engine) as conn:
        moment = persistence.db_now(conn) if now is None else now
        work = outstanding_work_seconds(conn)
        waits = p95_wait_seconds(conn, moment)
        running = live_workers(conn, moment)
        listening = someone_listening(conn, moment)
        requested = admin_state.scale_requests(conn, moment)
        decisions = []
        for name, config in sorted(pools.items()):
            state = PoolState(
                outstanding_work_s=work.get(name, 0.0),
                p95_wait_s=waits.get(name, 0.0),
                running_workers=running.get(name, 0),
                spend_today_usd=meter.charge(name, moment),
                listening=listening,
                primary_capacity=launcher.has_capacity(name, config.primary),
            )
            decision = decide(config, state)
            if name in requested:
                decision = dataclasses.replace(decision, workers=requested[name])
            held = name in requested or any(a.kind == ALERT_SPEND for a in decision.alerts)
            if held and running.get(name, 0) > decision.workers:
                gone = dismiss_surplus(conn, name, decision.workers, moment)
                running[name] = running.get(name, 0) - len(gone)
                if gone:
                    log.info("Dismissed %d %s workers: the pool is held at %d",
                             len(gone), name, decision.workers)
            for alert in decision.alerts:
                if alert.kind == ALERT_SPEND:
                    metrics.add("selecta_spend_ceiling_hits_total", ceiling="compute")
                alerts.raise_alert(
                    conn,
                    f"autoscale.{alert.kind}",
                    alert.message,
                    metadata={
                        "pool": alert.pool,
                        "workers": decision.workers,
                        "wanted": decision.wanted,
                    },
                )
            decisions.append(decision)
    failed = False
    said = {} if said is None else said
    for decision in decisions:
        fallback = decision.launch is not pools[decision.pool].primary
        try:
            launcher.scale(decision.pool, decision.workers, decision.launch, fallback=fallback,
                           live=running.get(decision.pool, 0))
        except Exception as error:  # noqa: BLE001 - one pool's provider error mustn't stop others
            reason = str(error) or type(error).__name__
            if said.get(decision.pool) != reason:
                said[decision.pool] = reason
                log.warning("Couldn't scale the %s pool: %s", decision.pool, reason)
            failed = True
            continue
        if said.pop(decision.pool, None) is not None:
            log.info("The %s pool scales again", decision.pool)
        # workers still running (idle before they leave, or draining) cost until they end
        billed = max(decision.workers, running.get(decision.pool, 0))
        meter.set(decision.pool, moment, billed, decision.launch)
    with persistence.transaction(engine) as conn:
        read_models.report(conn, "health.modal", 0.0 if failed else 1.0, None, moment)
        for decision in decisions:
            read_models.report(conn, "autoscale.workers", decision.workers,
                               {"pool": decision.pool}, moment)
    return decisions


def _flag_on() -> bool:
    from selecta import flags

    try:
        return flags.on(FLAG)
    except KeyError:
        return False


def maintenance_task(
    engine: Engine, env: Mapping[str, str] | None = None, launcher: Launcher | None = None
):
    """The `autoscale` maintenance task, or why it's off (a string)."""
    from selecta.work.maintenance import Task

    env = os.environ if env is None else env
    if launcher is None:
        modal = ModalLauncher.from_env(env)
        if not modal.configured:
            return "set " + ", ".join(MODAL_ENV)
        problem = modal.client_problem()
        if problem:
            return problem
        launcher = modal
    path = Path(env.get("SELECTA_WORKER_POOLS", "").strip() or POOLS_FILE)
    if not path.is_file():
        return f"set SELECTA_WORKER_POOLS to the pools file ({path} is missing)"
    pools = load_pools(path, env.get(MODAL_ENVIRONMENT, "").strip() or None)
    for name, why in sorted(blocked_pools().items()):
        if pools.pop(name, None) is not None:
            log.info("The %s pool is not scaled in this build: %s", name, why)
    meter = SpendMeter()
    said: dict[str, str] = {}

    def run(_fence) -> object:
        if not _flag_on():
            return 0
        return [(d.pool, d.workers) for d in tick(engine, pools, launcher, meter, said=said)]

    return Task("autoscale", TICK_S, run)


__all__ = [
    "FLAG",
    "MODAL_ENV",
    "MODAL_ENVIRONMENT",
    "MODAL_FUNCTIONS",
    "Launcher",
    "ModalLauncher",
    "SpendMeter",
    "blocked_pools",
    "dismiss_surplus",
    "live_workers",
    "maintenance_task",
    "p95_wait_seconds",
    "someone_listening",
    "tick",
]
