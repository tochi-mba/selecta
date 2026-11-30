"""The Service health alert rules: when the API's own numbers should reach an Owner.

Four rules, each read from what the API processes and members' browsers wrote
(`observability.health_schema`):

- `service.memory_high`: a live API process used 85% or more of the instance's memory limit at
  some point in the last 5 minutes (`SELECTA_MEMORY_LIMIT_MB`, else the container's limit, else
  512 MB). Upload checks run in child processes the container counts too.
- `service.latency_high`: the 95th percentile of request time stayed over 5 seconds in each of the
  last 5 whole minutes, across every process, with at least 5 requests in each minute. The upload
  check (`upload checks`) and CORS preflights are left out: the first waits for the check queue
  by design, the second never reaches the app.
- `service.restarts`: in the last hour, `SELECTA_HEALTH_RESTARTS_PER_HOUR` (3) or more API
  processes ended without a clean stop (killed for memory, or crashed). A deploy stops cleanly
  and does not count.
- `service.browsers_unreachable`: members' browsers reported `SELECTA_HEALTH_UNREACHABLE_EPISODES`
  (20) or more episodes of "SelectaDJ's service isn't answering" that ended in the last 10
  minutes (`cloud.connection_reports`). Many short episodes are the service flapping.

`evaluate()` says, for each rule, whether it fires now, with the measured value: the console
shows it live. `watch()`, the maintenance leader's `service_health` task (every minute), raises a
`platform_alerts` row for a rule that fires, at most once per rule an hour (like `queue_watch`),
and drops rows older than their keeping time. `conditions()` hands firing rules to the operator
alert mail (`notify.operator_alerts`), so they also reach the operator's inbox.
"""

from __future__ import annotations

import os
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from typing import Any

import sqlalchemy as sa
from sqlalchemy.engine import Connection, Engine

from selecta.observability import service_health as health
from selecta.observability.health_schema import (
    KEEP_BUCKETS_S,
    KEEP_EPISODES_S,
    KEEP_PROCESSES_S,
    connection_episodes,
    service_health_buckets,
    service_processes,
)
from selecta.persistence import db_now, transaction

MEMORY_SHARE = 0.85
MEMORY_LOOKBACK_S = 300
LATENCY_MS = 5_000
LATENCY_MINUTES = 5
LATENCY_MIN_REQUESTS = 5
RESTARTS_ENV = "SELECTA_HEALTH_RESTARTS_PER_HOUR"
DEFAULT_RESTARTS = 3
EPISODES_ENV = "SELECTA_HEALTH_UNREACHABLE_EPISODES"
DEFAULT_EPISODES = 20
EPISODE_WINDOW_S = 600
ALIVE_S = 180
ALERT_EVERY_S = 3_600
WATCH_EVERY_S = 60.0
NOT_IN_LATENCY = (health.UPLOAD_CHECK_GROUP, "preflight")

MEMORY = "service.memory_high"
LATENCY = "service.latency_high"
RESTARTS = "service.restarts"
BROWSERS = "service.browsers_unreachable"
KINDS = (MEMORY, LATENCY, RESTARTS, BROWSERS)


@dataclass
class RuleState:
    kind: str
    label: str
    state: str
    """firing, ok, or unknown (nothing measured it yet)."""
    value: str
    threshold: str
    means: str
    todo: str
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _setting(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    try:
        value = int(raw) if raw else default
    except ValueError:
        return default
    return value if value > 0 else default


def restarts_threshold() -> int:
    return _setting(RESTARTS_ENV, DEFAULT_RESTARTS)


def episodes_threshold() -> int:
    return _setting(EPISODES_ENV, DEFAULT_EPISODES)


def _mb(value: float | None) -> str:
    return "unknown" if value is None else f"{value / 1024 / 1024:.0f} MB"


def alive_processes(conn: Connection, now: float) -> list[dict[str, Any]]:
    rows = conn.execute(sa.select(service_processes).where(
        service_processes.c.stopped_at.is_(None),
        service_processes.c.last_seen_at >= now - ALIVE_S)).mappings()
    return [dict(row) for row in rows]


def memory_rule(conn: Connection, now: float) -> RuleState:
    words = ("Memory: 85% of the instance's limit",
             "The API process is close to being killed for memory: Render restarts it, every "
             "request in flight fails and browsers say the service isn't answering.",
             "Look at Upload pipeline: many checks at once raise memory. Lower "
             "SELECTA_UPLOAD_CHECKS_AT_ONCE, or give the API service a bigger instance (and set "
             "SELECTA_MEMORY_LIMIT_MB to match).")
    processes = alive_processes(conn, now)
    if not processes:
        return RuleState(MEMORY, words[0], "unknown", "no live API process has reported",
                         "85%", words[1], words[2])
    peaks = _recent_memory_peaks(conn, now)
    worst_share, worst = -1.0, None
    for process in processes:
        limit = process["memory_limit_bytes"]
        used = max(filter(None, [peaks.get(process["process_id"]),
                                 (process["gauges"] or {}).get("memory_bytes")]), default=None)
        if not limit or used is None:
            continue
        share = float(used) / float(limit)
        if share > worst_share:
            worst_share, worst = share, (process, used, limit)
    if worst is None:
        return RuleState(MEMORY, words[0], "unknown", "memory can't be read on this instance",
                         "85%", words[1], words[2])
    process, used, limit = worst
    state = "firing" if worst_share >= MEMORY_SHARE else "ok"
    return RuleState(MEMORY, words[0], state,
                     f"{_mb(used)} of {_mb(limit)} ({worst_share:.0%}) at most in 5 minutes",
                     "85%", words[1], words[2],
                     {"used_bytes": used, "limit_bytes": limit, "host": process["host"]})


def _recent_memory_peaks(conn: Connection, now: float) -> dict[str, float]:
    rows = conn.execute(sa.select(service_health_buckets.c.process_id,
                                  service_health_buckets.c.data).where(
        service_health_buckets.c.span == health.MINUTE,
        service_health_buckets.c.start >= now - MEMORY_LOOKBACK_S - health.MINUTE)).all()
    peaks: dict[str, float] = {}
    for process_id, data in rows:
        value = ((data or {}).get("mem") or {}).get("ws_max")
        if value is not None:
            peaks[process_id] = max(peaks.get(process_id, 0.0), float(value))
    return peaks


def minute_totals(conn: Connection, since: float, until: float,
                  leave_out: Iterable[str] = NOT_IN_LATENCY) -> dict[int, dict[str, Any]]:
    """Every process's minutes from `since` to before `until`, merged per minute, with the
    groups in `leave_out` dropped: {start: {"n", "h"}}."""
    skip = set(leave_out)
    rows = conn.execute(sa.select(service_health_buckets.c.start, service_health_buckets.c.data)
                        .where(service_health_buckets.c.span == health.MINUTE,
                               service_health_buckets.c.start >= since,
                               service_health_buckets.c.start < until)).all()
    out: dict[int, dict[str, Any]] = {}
    for start, data in rows:
        total = out.setdefault(int(start), health.empty_group())
        for name, numbers in ((data or {}).get("g") or {}).items():
            if name not in skip:
                health.add_group(total, numbers)
    return out


def latency_rule(conn: Connection, now: float) -> RuleState:
    label = "Requests: slower than 5 seconds for 5 minutes"
    means = ("Members wait seconds for every page and action, and browsers may call the service "
             "down while it is only slow.")
    todo = ("Look at Slow routes and Upload pipeline. Checks waiting stays high: lower "
            "SELECTA_UPLOAD_CHECKS_AT_ONCE or give the API more CPU. One route slow alone: read "
            "its logs.")
    current = int(now // health.MINUTE) * health.MINUTE
    since = current - LATENCY_MINUTES * health.MINUTE
    minutes = minute_totals(conn, since, current)
    if not minutes:
        return RuleState(LATENCY, label, "unknown", "no requests measured in the last 5 minutes",
                         "95th percentile over 5 s", means, todo)
    p95s = []
    for start in range(since, current, health.MINUTE):
        numbers = minutes.get(start)
        p95 = health.percentile(numbers["h"], 0.95) if numbers else None
        p95s.append(None if not numbers or numbers["n"] < LATENCY_MIN_REQUESTS else p95)
    slow = [p for p in p95s if p is not None and p > LATENCY_MS]
    state = "firing" if len(slow) == LATENCY_MINUTES else "ok"
    shown = ", ".join("quiet" if p is None else f"{p / 1000:.1f} s" for p in p95s)
    return RuleState(LATENCY, label, state, f"95th percentile per minute: {shown}",
                     "95th percentile over 5 s", means, todo, {"p95_ms": p95s})


def restart_counts(conn: Connection, now: float, since: float) -> dict[str, int]:
    starts = conn.execute(sa.select(sa.func.count()).where(
        service_processes.c.started_at >= since)).scalar_one()
    unclean = conn.execute(sa.select(sa.func.count()).where(
        service_processes.c.stopped_at.is_(None),
        service_processes.c.last_seen_at < now - ALIVE_S,
        service_processes.c.last_seen_at >= since)).scalar_one()
    return {"starts": int(starts), "unclean": int(unclean)}


def restarts_rule(conn: Connection, now: float) -> RuleState:
    limit = restarts_threshold()
    counts = restart_counts(conn, now, now - 3_600)
    state = "firing" if counts["unclean"] >= limit else "ok"
    return RuleState(
        RESTARTS, "Restarts: processes ending without a clean stop", state,
        f"{counts['unclean']} ended without a clean stop, {counts['starts']} started, "
        "in the last hour",
        f"{limit} in an hour",
        "The API keeps being killed or crashing; each time, requests in flight fail and "
        "uploads stall until it is back.",
        "Look at Memory first (most restarts are out of memory), then the API service's logs "
        "in Render around the times listed under Processes.", counts)


def browsers_rule(conn: Connection, now: float) -> RuleState:
    limit = episodes_threshold()
    since = now - EPISODE_WINDOW_S
    count, accounts = conn.execute(sa.select(
        sa.func.count(), sa.func.count(sa.distinct(connection_episodes.c.workspace_id))).where(
        connection_episodes.c.kind == "unreachable",
        connection_episodes.c.ended_at >= since)).one()
    state = "firing" if int(count) >= limit else "ok"
    return RuleState(
        BROWSERS, "Browsers: many “service isn't answering” episodes", state,
        f"{int(count)} episodes from {int(accounts)} accounts in the last 10 minutes",
        f"{limit} in 10 minutes",
        "Members see “SelectaDJ's service isn't answering” come and go. Many short episodes "
        "mean the service is flapping: up, then too slow or restarting.",
        "Look at Memory, Restarts and Requests on this page: one of them is usually why. If "
        "they are fine, check Render's status and the API's custom domain.",
        {"episodes": int(count), "accounts": int(accounts)})


def evaluate(conn: Connection, now: float | None = None) -> list[RuleState]:
    moment = db_now(conn) if now is None else now
    return [memory_rule(conn, moment), latency_rule(conn, moment), restarts_rule(conn, moment),
            browsers_rule(conn, moment)]


def prune(conn: Connection, now: float) -> None:
    conn.execute(service_health_buckets.delete().where(
        service_health_buckets.c.start < now - KEEP_BUCKETS_S))
    conn.execute(service_processes.delete().where(
        service_processes.c.last_seen_at < now - KEEP_PROCESSES_S))
    conn.execute(connection_episodes.delete().where(
        connection_episodes.c.ended_at < now - KEEP_EPISODES_S))


def watch(engine: Engine, now: float | None = None) -> list[str]:
    """Raise an alert for each firing rule not alerted on in the last hour, and prune old rows.
    Returns the kinds raised. Does nothing but prune while `admin.service_health` is off."""
    from selecta.admin import alerts
    from selecta.admin.schema import platform_alerts

    raised: list[str] = []
    with transaction(engine) as conn:
        moment = db_now(conn) if now is None else now
        prune(conn, moment)
        if not health.enabled():
            return raised
        recent = set(conn.execute(sa.select(platform_alerts.c.kind).where(
            platform_alerts.c.kind.in_(KINDS),
            platform_alerts.c.created_at >= moment - ALERT_EVERY_S)).scalars())
        for rule in evaluate(conn, moment):
            if rule.state != "firing" or rule.kind in recent:
                continue
            alerts.raise_alert(conn, rule.kind, f"{rule.label}: {rule.value}. {rule.todo}",
                               metadata={"value": rule.value, **_plain(rule.metadata)})
            raised.append(rule.kind)
    return raised


def _plain(metadata: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in metadata.items()
            if isinstance(value, (int, float, str, list)) or value is None}


def task(engine: Engine):
    """The maintenance leader's `service_health` task."""
    from selecta.work.maintenance import Task

    return Task("service_health", WATCH_EVERY_S, lambda _fence: watch(engine))


def conditions(conn: Connection, now: float) -> list:
    """Firing rules as operator alert mail conditions (`notify.operator_alerts`)."""
    from selecta.notify.operator_alerts import Condition

    if not health.enabled():
        return []
    return [Condition(f"service:{rule.kind.removeprefix('service.')}", rule.label, rule.means,
                      rule.todo, (f"Measured: {rule.value}.",))
            for rule in evaluate(conn, now) if rule.state == "firing"]


TITLES = {
    "memory_high": "Memory: 85% of the instance's limit",
    "latency_high": "Requests: slower than 5 seconds for 5 minutes",
    "restarts": "Restarts: processes ending without a clean stop",
    "browsers_unreachable": "Browsers: many “service isn't answering” episodes",
}

__all__ = ["BROWSERS", "KINDS", "LATENCY", "MEMORY", "RESTARTS", "RuleState", "TITLES",
           "conditions", "evaluate", "minute_totals", "prune", "restart_counts", "task",
           "watch"]
