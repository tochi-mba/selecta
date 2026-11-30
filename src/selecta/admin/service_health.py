"""The Service health page in one read (`GET /api/admin/health`, flag `admin.service_health`).

For the last hour or day it answers four questions, each a section that can fail on its own:

- **API**: every API process seen (where it ran, when it started, whether it is live, ended
  cleanly or ended without a clean stop), memory now and its peak against the limit, process
  starts and unclean ends, requests per route group with the 50th, 95th and 99th percentile
  times, 5xx answers, requests over 5 and over 20 seconds, and the slowest routes. From what each
  process measured itself (`observability.service_health`) and wrote once a minute; the hour reads
  minute buckets, the day hour buckets.
- **Upload pipeline**: uploads planned, transfers finished, accepted and refused (by code) from
  the upload sessions themselves, so a restart loses nothing; songs uploaded and waiting for
  their check now; checks waiting and running now (each live process's last report), the average
  and longest wait for a check and the `upload_check_busy` refusals (the processes' counts); bytes
  accepted per hour; and the accounts uploading most.
- **Browsers**: the connection episodes members' browsers reported (`cloud.connection_reports`):
  how many times SelectaDJ's service didn't answer them, how long each lasted, how many accounts,
  and the busiest five minutes, so flapping shows as many short episodes.
- **Alert rules**: each rule's state now (`admin.service_health_rules.evaluate`) and the alerts
  it raised in the last day.

Needs `platform.dashboard.read` (every staff role). Accounts are named (email, and a link to the
customer) only for roles that can open customers (`accounts.list`), as on the Workers page; others
see workspace ids. A read that names accounts is audited (`admin.service_health.read`).
"""

from __future__ import annotations

import statistics
from collections.abc import Callable
from typing import Any

import sqlalchemy as sa
from sqlalchemy.engine import Connection

from selecta.admin import service_health_rules as rules
from selecta.authz import audit
from selecta.authz.check import Actor, authorize, find_assignment
from selecta.identity.schema import users, workspaces
from selecta.observability import service_health as health
from selecta.observability.health_schema import (
    connection_episodes,
    service_health_buckets,
    service_processes,
)
from selecta.persistence import db_now

WINDOWS = {"hour": 3_600, "day": 86_400}
TOP_ACCOUNTS = 5
TOP_ROUTES = 20
PROCESSES_SHOWN = 30
EPISODES_READ = 5_000
LENGTHS = ((5_000, "under 5 s"), (30_000, "5 to 30 s"), (120_000, "30 s to 2 min"),
           (600_000, "2 to 10 min"), (None, "10 min or more"))
SLICE_S = 300


def _section(conn: Connection, name: str, read: Callable[[], Any]) -> Any:
    savepoint = conn.begin_nested()
    try:
        found = read()
    except Exception as error:  # noqa: BLE001 - one section failing must not blank the page
        savepoint.rollback()
        return {"error": f"Couldn't read {name} ({type(error).__name__}). The rest of the page "
                         "is current."}
    savepoint.commit()
    return found


def _buckets(conn: Connection, now: float, seconds: int) -> list[tuple[str, int, dict]]:
    span = health.MINUTE if seconds <= health.HOUR else health.HOUR
    first = int((now - seconds) // span) * span + span
    rows = conn.execute(sa.select(service_health_buckets.c.process_id,
                                  service_health_buckets.c.start, service_health_buckets.c.data)
                        .where(service_health_buckets.c.span == span,
                               service_health_buckets.c.start >= first)).all()
    return [(process_id, int(start), data or {}) for process_id, start, data in rows]


def _group_json(name: str, numbers: dict[str, Any]) -> dict[str, Any]:
    histogram = numbers["h"]
    return {"group": name, "requests": numbers["n"], "errors_5xx": numbers["e"],
            "over_5s": numbers["s5"], "over_20s": numbers["s20"],
            "p50_ms": health.percentile(histogram, 0.50),
            "p95_ms": health.percentile(histogram, 0.95),
            "p99_ms": health.percentile(histogram, 0.99),
            "max_ms": numbers["max"] or None,
            "mean_ms": numbers["sum"] / numbers["n"] if numbers["n"] else None}


def _process_json(row: dict[str, Any], now: float, peak: float | None) -> dict[str, Any]:
    gauges = row["gauges"] or {}
    alive = row["stopped_at"] is None and now - row["last_seen_at"] <= rules.ALIVE_S
    ended = ("clean" if row["stopped_at"] is not None
             else None if alive else "without a clean stop")
    return {"process_id": row["process_id"], "host": row["host"],
            "started_at": row["started_at"], "last_seen_at": row["last_seen_at"],
            "stopped_at": row["stopped_at"], "alive": alive, "ended": ended,
            "memory_bytes": gauges.get("memory_bytes"), "peak_bytes": peak,
            "limit_bytes": row["memory_limit_bytes"], "limit_source": gauges.get("limit_source"),
            "checks_waiting": gauges.get("checks_waiting", 0) if alive else 0,
            "checks_running": gauges.get("checks_running", 0) if alive else 0}


def api(conn: Connection, now: float, seconds: int) -> dict[str, Any]:
    since = now - seconds
    buckets = _buckets(conn, now, seconds)
    total = health.empty_bucket()
    peaks: dict[str, float] = {}
    for process_id, _start, data in buckets:
        health.merge(total, data)
        peak = (data.get("mem") or {}).get("ws_max")
        if peak is not None:
            peaks[process_id] = max(peaks.get(process_id, 0.0), float(peak))
    rows = conn.execute(sa.select(service_processes).where(sa.or_(
        service_processes.c.last_seen_at >= since, service_processes.c.started_at >= since))
        .order_by(service_processes.c.started_at.desc()).limit(PROCESSES_SHOWN)).mappings()
    processes = [_process_json(dict(row), now, peaks.get(row["process_id"])) for row in rows]
    alive = [p for p in processes if p["alive"]]
    groups = [_group_json(name, numbers) for name, numbers in total["g"].items()]
    groups.sort(key=lambda g: (-(g["p95_ms"] or 0.0), g["group"]))
    everything = health.empty_group()
    for name, numbers in total["g"].items():
        if name not in rules.NOT_IN_LATENCY:
            health.add_group(everything, numbers)
    slow = sorted(total["slow"].items(), key=lambda item: (-item[1][0], item[0]))[:TOP_ROUTES]
    now_values = [p["memory_bytes"] for p in alive if p["memory_bytes"] is not None]
    limits = [p["limit_bytes"] for p in alive if p["limit_bytes"]] or [
        p["limit_bytes"] for p in processes if p["limit_bytes"]]
    peak_all = max(peaks.values(), default=None)
    return {
        "measured": bool(buckets),
        "processes": processes,
        "live_processes": len(alive),
        "memory": {"now_bytes": max(now_values, default=None), "peak_bytes": peak_all,
                   "limit_bytes": max(limits, default=None),
                   "limit_source": next((p["limit_source"] for p in alive
                                         if p["limit_source"]), None)},
        "restarts": rules.restart_counts(conn, now, since),
        "total": _group_json("all", everything),
        "groups": groups,
        "slow_routes": [{"route": route, "over_5s": over5, "over_20s": over20}
                        for route, (over5, over20) in slow],
        "checks": total["chk"],
    }


# --- uploads -----------------------------------------------------------------------------------


def _refusal_code(reason: str | None) -> str:
    from selecta.storage import upload_identity
    from selecta.storage.api import GENERIC_REJECTION
    from selecta.storage.audio_check import MESSAGES

    words = (reason or "").strip()
    for code, message in MESSAGES.items():
        if words == message:
            return code
    if words == GENERIC_REJECTION:
        return "unreadable_audio"
    if words == upload_identity.MISMATCH_WORDS:
        return upload_identity.MISMATCH
    return "other"


def _named(conn: Connection, actor: Actor, workspace_ids: list[str]) -> tuple[bool, dict]:
    may_open = find_assignment(conn, actor.user_id, "accounts.list") is not None
    if not may_open or not workspace_ids:
        return may_open, {}
    owners = {w: (u, e) for w, u, e in conn.execute(
        sa.select(workspaces.c.id, users.c.id, users.c.email)
        .select_from(workspaces.join(users, users.c.id == workspaces.c.owner_user_id))
        .where(workspaces.c.id.in_(workspace_ids)))}
    return True, owners


def _who(workspace_id: str, owners: dict) -> dict[str, Any]:
    user_id, email = owners.get(workspace_id, (None, None))
    return {"workspace_id": workspace_id, "user_id": user_id, "email": email}


def uploads(conn: Connection, actor: Actor, now: float, seconds: int,
            processes: list[dict[str, Any]] | None, checks: dict[str, Any] | None,
            named: list[int]) -> dict[str, Any]:
    from selecta.storage import sandbox
    from selecta.storage.schema import upload_sessions as us

    since = now - seconds
    finished = ("completed", "accepted", "rejected")
    planned = conn.execute(sa.select(sa.func.count()).where(us.c.created_at >= since)).scalar_one()
    by_status = dict(conn.execute(
        sa.select(us.c.status, sa.func.count()).where(us.c.updated_at >= since,
                                                      us.c.status.in_(finished))
        .group_by(us.c.status)).all())
    accepted_bytes = conn.execute(sa.select(sa.func.coalesce(sa.func.sum(us.c.declared_size), 0))
                                  .where(us.c.updated_at >= since, us.c.status == "accepted")
                                  ).scalar_one()
    refusals: dict[str, int] = {}
    for reason, count in conn.execute(sa.select(us.c.error, sa.func.count()).where(
            us.c.updated_at >= since, us.c.status == "rejected").group_by(us.c.error)).all():
        code = _refusal_code(reason)
        refusals[code] = refusals.get(code, 0) + int(count)
    waiting_check = conn.execute(sa.select(sa.func.count()).where(
        # completed and not checked yet, or handed to a worker (`storage.upload_check_worker`)
        us.c.status.in_(("completed", "checking")), us.c.expires_at > now)).scalar_one()
    activity = sa.func.count()
    top = conn.execute(
        sa.select(us.c.workspace_id, activity,
                  sa.func.sum(sa.case((us.c.status == "accepted", 1), else_=0)),
                  sa.func.sum(sa.case((us.c.status == "rejected", 1), else_=0)),
                  sa.func.sum(sa.case((us.c.status == "accepted", us.c.declared_size), else_=0)))
        .where(sa.or_(us.c.created_at >= since, us.c.updated_at >= since))
        .group_by(us.c.workspace_id).order_by(activity.desc()).limit(TOP_ACCOUNTS)).all()
    may_open, owners = _named(conn, actor, [row[0] for row in top])
    named.append(sum(1 for row in top if row[0] in owners))
    live = [p for p in (processes or []) if p["alive"]]
    chk = checks or health.empty_bucket()["chk"]
    hours = seconds / 3_600
    return {
        "planned": int(planned),
        "finished": sum(int(v) for v in by_status.values()),
        "accepted": int(by_status.get("accepted", 0)),
        "refused": int(by_status.get("rejected", 0)),
        "refused_by_code": sorted(({"code": c, "count": n} for c, n in refusals.items()),
                                  key=lambda item: -item["count"]),
        "waiting_for_check": int(waiting_check),
        "checks_waiting_now": sum(int(p["checks_waiting"] or 0) for p in live),
        "checks_running_now": sum(int(p["checks_running"] or 0) for p in live),
        "check_waits": int(chk.get("waits", 0)),
        "check_wait_avg_s": chk["wait_sum"] / chk["waits"] if chk.get("waits") else None,
        "check_wait_max_s": chk.get("wait_max") if chk.get("waits") else None,
        "busy_429": int(chk.get("busy", 0)),
        "checks_done": int(chk.get("done", 0)),
        "bytes_accepted": int(accepted_bytes or 0),
        "bytes_per_hour": int(accepted_bytes or 0) / hours if hours else None,
        "checks_at_once": sandbox.checks_at_once(),
        "check_wait_s": sandbox.check_wait_s(),
        "accounts": [{**_who(row[0], owners), "uploads": int(row[1]), "accepted": int(row[2] or 0),
                      "refused": int(row[3] or 0), "bytes_accepted": int(row[4] or 0)}
                     for row in top],
        "can_open": may_open,
    }


# --- browsers ----------------------------------------------------------------------------------


def browsers(conn: Connection, actor: Actor, now: float, seconds: int,
             named: list[int]) -> dict[str, Any]:
    since = now - seconds
    rows = conn.execute(sa.select(connection_episodes.c.workspace_id, connection_episodes.c.kind,
                                  connection_episodes.c.lasted_ms, connection_episodes.c.ended,
                                  connection_episodes.c.ended_at)
                        .where(connection_episodes.c.ended_at >= since)
                        .order_by(connection_episodes.c.ended_at.desc())
                        .limit(EPISODES_READ)).all()
    unreachable = [row for row in rows if row.kind == "unreachable"]
    lengths = sorted(int(row.lasted_ms) for row in unreachable)
    spread = []
    for upper, label in LENGTHS:
        lower = spread[-1]["below_ms"] if spread else 0
        count = sum(1 for ms in lengths if ms >= lower and (upper is None or ms < upper))
        spread.append({"label": label, "count": count, "below_ms": upper or lower})
    slices: dict[int, int] = {}
    per_account: dict[str, int] = {}
    for row in unreachable:
        key = int(row.ended_at // SLICE_S)
        slices[key] = slices.get(key, 0) + 1
        per_account[row.workspace_id] = per_account.get(row.workspace_id, 0) + 1
    busiest = max(slices.items(), key=lambda item: (item[1], item[0]), default=None)
    top = sorted(per_account.items(), key=lambda item: -item[1])[:TOP_ACCOUNTS]
    may_open, owners = _named(conn, actor, [workspace for workspace, _ in top])
    named.append(sum(1 for workspace, _ in top if workspace in owners))
    return {
        "unreachable": len(unreachable),
        "offline": sum(1 for row in rows if row.kind == "offline"),
        "accounts": len(per_account),
        "closed_while_unreachable": sum(1 for row in unreachable if row.ended == "open"),
        "median_ms": statistics.median(lengths) if lengths else None,
        "longest_ms": lengths[-1] if lengths else None,
        "short_share": (sum(1 for ms in lengths if ms < 30_000) / len(lengths)
                        if lengths else None),
        "lengths": [{"label": item["label"], "count": item["count"]} for item in spread],
        "busiest_five_minutes": ({"count": busiest[1], "at": busiest[0] * SLICE_S}
                                 if busiest else None),
        "accounts_top": [{**_who(workspace, owners), "episodes": count}
                         for workspace, count in top],
        "can_open": may_open,
        "capped": len(rows) >= EPISODES_READ,
    }


# --- the whole page ----------------------------------------------------------------------------


def recent_alerts(conn: Connection, now: float) -> list[dict[str, Any]]:
    from selecta.admin.schema import platform_alerts

    rows = conn.execute(
        sa.select(platform_alerts.c.id, platform_alerts.c.created_at, platform_alerts.c.kind,
                  platform_alerts.c.summary, platform_alerts.c.acknowledged_at)
        .where(platform_alerts.c.kind.in_(rules.KINDS),
               platform_alerts.c.created_at >= now - 86_400)
        .order_by(platform_alerts.c.created_at.desc()).limit(20)).mappings()
    return [dict(row) for row in rows]


def status(conn: Connection, actor: Actor, window: str = "hour") -> dict[str, Any]:
    """The page (module notes). Needs `platform.dashboard.read`."""
    authorize(conn, actor, "platform.dashboard.read")
    if window not in WINDOWS:
        raise ValueError("The window is hour or day.")
    seconds = WINDOWS[window]
    now = db_now(conn)
    named: list[int] = []
    found_api = _section(conn, "the API numbers", lambda: api(conn, now, seconds))
    good_api = found_api if "error" not in found_api else None
    out = {
        "now": now,
        "window": window,
        "api": found_api,
        "uploads": _section(conn, "the upload pipeline", lambda: uploads(
            conn, actor, now, seconds, good_api and good_api["processes"],
            good_api and good_api["checks"], named)),
        "browsers": _section(conn, "the browser reports",
                             lambda: browsers(conn, actor, now, seconds, named)),
        "rules": _section(conn, "the alert rules",
                          lambda: [rule.to_dict() for rule in rules.evaluate(conn, now)]),
        "alerts": _section(conn, "the recent alerts", lambda: recent_alerts(conn, now)),
        "settings": {"restarts_per_hour": rules.restarts_threshold(),
                     "unreachable_episodes": rules.episodes_threshold(),
                     "memory_limit_env": health.MEMORY_LIMIT_ENV},
    }
    if sum(named):
        audit.record(conn, actor_id=actor.user_id, action="admin.service_health.read",
                     result=audit.AuditResult.SUCCESS, request_id=actor.request_id,
                     metadata={"window": window, "accounts_named": sum(named)})
    return out


__all__ = ["WINDOWS", "api", "browsers", "status", "uploads"]
