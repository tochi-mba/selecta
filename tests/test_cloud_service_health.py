"""The staff console's Service health page: what the API measures about itself, how it is written,
what the page answers, the browsers' connection reports, and the four alert rules.

The request timer's own cost is measured here (`test_the_request_timer_costs_microseconds`) and
printed, so a change that makes it expensive fails before it reaches a small instance.
"""

from __future__ import annotations

import asyncio
import time

import pytest
import sqlalchemy as sa
from cloud_helpers import cloud_settings
from fastapi.testclient import TestClient
from support.cloud_admin_routes import Tokens, _staff

from selecta import flags
from selecta.admin import service_health_rules as rules
from selecta.admin.schema import platform_alerts
from selecta.api_cloud import create_cloud_app
from selecta.authz.schema import audit_events
from selecta.identity import accounts
from selecta.observability import service_health as health
from selecta.observability.health_schema import (
    connection_episodes,
    service_health_buckets,
    service_processes,
)
from selecta.observability.service_health_flush import Flusher, ServiceHealthMiddleware
from selecta.persistence import db_now, new_id, transaction
from selecta.storage import sandbox
from selecta.storage.audio_check import MESSAGES
from selecta.storage.schema import upload_sessions

# --- the recorder ------------------------------------------------------------------------------


def test_route_groups_name_the_first_segment_and_keep_the_upload_check_apart():
    assert health.group_of("GET /api/uploads/{session_id}") == "uploads"
    assert health.group_of("POST /api/uploads/{session_id}/complete") == "upload checks"
    assert health.group_of("OPTIONS /api/account") == "preflight"
    assert health.group_of("GET unmatched") == "unmatched"


def test_percentiles_come_from_the_histogram_and_interpolate_inside_a_bucket():
    recorder = health.Recorder(clock=lambda: 600.0)
    for ms in [20] * 90 + [6_000] * 10:
        recorder.request("GET /api/account", 200, ms / 1000)
    [(span, _start, data), _hour] = recorder.rows()
    numbers = data["g"]["account"]
    assert (span, numbers["n"], numbers["s5"], numbers["s20"]) == (60, 100, 10, 0)
    assert 10 <= health.percentile(numbers["h"], 0.5) <= 25
    assert 5_000 < health.percentile(numbers["h"], 0.95) <= 10_000
    assert health.percentile(health.empty_group()["h"], 0.95) is None
    assert data["slow"] == {"GET /api/account": [10, 0]}


def test_a_written_minute_is_forgotten_but_its_hour_stays_whole():
    now = [3_600.0 * 10 + 30]
    recorder = health.Recorder(clock=lambda: now[0])
    recorder.request("GET /api/a", 500, 0.01)
    recorder.written(now[0] + 60)  # the next minute: the first one is done
    now[0] += 60
    recorder.request("GET /api/a", 200, 0.01)
    rows = recorder.rows()
    minutes = [data for span, _start, data in rows if span == 60]
    [hour] = [data for span, _start, data in rows if span == 3600]
    assert len(minutes) == 1 and minutes[0]["g"]["a"]["n"] == 1
    assert (hour["g"]["a"]["n"], hour["g"]["a"]["e"]) == (2, 1)


def test_the_request_timer_costs_microseconds():
    """The middleware's own cost per request, against the same app without it."""

    async def app(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    async def receive():
        return {"type": "http.request"}

    async def send(_message):
        return None

    timed = ServiceHealthMiddleware(app, engine=None, recorder=health.Recorder(),
                                    flusher=Flusher(None, every_s=0))
    scope = {"type": "http", "path": "/api/account", "method": "GET"}
    rounds = 20_000

    async def run(target) -> float:
        began = time.perf_counter()
        for _ in range(rounds):
            await target(dict(scope), receive, send)
        return (time.perf_counter() - began) / rounds

    bare = min(asyncio.run(run(app)) for _ in range(3))
    wrapped = min(asyncio.run(run(timed)) for _ in range(3))
    overhead_us = (wrapped - bare) * 1e6
    print(f"service health middleware: {overhead_us:.1f} us a request")
    assert overhead_us < 50


def test_the_check_queue_counts_waits_turns_and_busy_refusals(monkeypatch):
    monkeypatch.setenv(sandbox.CHECKS_AT_ONCE_ENV, "1")
    monkeypatch.setenv(sandbox.CHECK_WAIT_ENV, "0.01")
    health.RECORDER.reset()
    with sandbox.check_slot():
        assert health.RECORDER.gauges() == {"checks_waiting": 0, "checks_running": 1}
        with pytest.raises(sandbox.Busy):
            with sandbox.check_slot():
                pass
    checks = health.RECORDER.rows()[0][2]["chk"]
    assert (checks["waits"], checks["busy"], checks["done"], checks["running_max"]) == (2, 1, 1, 1)
    assert health.RECORDER.gauges() == {"checks_waiting": 0, "checks_running": 0}
    health.RECORDER.reset()


# --- writing ------------------------------------------------------------------------------------


def test_a_process_records_its_start_its_minutes_and_its_clean_stop(sqlite_engine):
    recorder = health.Recorder(clock=time.time)
    recorder.request("GET /api/account", 200, 0.2)
    flusher = Flusher(sqlite_engine, recorder, every_s=60, process_id="p-test")
    flusher.started_at = time.time()
    assert flusher.flush()
    with transaction(sqlite_engine) as conn:
        row = conn.execute(sa.select(service_processes)).mappings().one()
        spans = sorted(conn.execute(sa.select(service_health_buckets.c.span)).scalars())
    assert row["process_id"] == "p-test" and row["stopped_at"] is None
    assert row["memory_limit_bytes"] > 0 and spans == [60, 3600]
    flusher.flush(stopping=True)
    with transaction(sqlite_engine) as conn:
        assert conn.execute(sa.select(service_processes.c.stopped_at)).scalar_one() is not None


# --- the page and the reports through the API ----------------------------------------------------


@pytest.fixture
def world(sqlite_engine, monkeypatch):
    monkeypatch.setenv("SELECTA_SERVICE_HEALTH_FLUSH_S", "0")
    tokens = Tokens()
    owner = tokens.add("owner", "staff-owner", session_id="owner-session")
    operator = tokens.add("operator", "staff-operator", session_id="operator-session")
    customer = tokens.add("customer", "customer", session_id="customer-session")
    with transaction(sqlite_engine) as conn:
        _, owner_session = _staff(conn, owner, "owner")
        _, operator_session = _staff(conn, operator, "operator")
        member = accounts.provision(conn, customer, age_confirmed=True)
    health.RECORDER.reset()
    app = create_cloud_app(cloud_settings(), engine=sqlite_engine, verifier=tokens)
    with TestClient(app) as http:
        yield {
            "http": http, "engine": sqlite_engine, "workspace": member.workspace.id,
            "owner": {"Authorization": "Bearer owner", "X-Admin-Session": owner_session},
            "operator": {"Authorization": "Bearer operator", "X-Admin-Session": operator_session},
            "customer": {"Authorization": "Bearer customer"},
        }
    health.RECORDER.reset()


def _upload(conn, workspace_id: str, status: str, *, error: str | None = None,
            size: int = 1_000_000) -> None:
    now = db_now(conn)
    conn.execute(upload_sessions.insert().values(
        id=new_id(), workspace_id=workspace_id, display_name="song.flac", declared_size=size,
        content_type="audio/flac", part_size=size, staging_key=f"staging/{new_id()}",
        status=status, error=error, created_at=now, updated_at=now, expires_at=now + 3_600))


def test_a_browser_reports_its_episodes_and_the_page_shows_them(world):
    http = world["http"]
    sent = http.post("/api/account/connection-report", headers=world["customer"], json={
        "episodes": [{"kind": "unreachable", "lasted_ms": 4_000, "ended": "back", "ago_s": 3},
                     {"kind": "unreachable", "lasted_ms": 90_000, "ended": "open"},
                     {"kind": "offline", "lasted_ms": 2_000, "ended": "back"}]})
    assert sent.status_code == 204, sent.text
    bad = http.post("/api/account/connection-report", headers=world["customer"],
                    json={"episodes": [{"kind": "slow", "lasted_ms": 1, "ended": "back"}]})
    assert bad.status_code == 422
    with transaction(world["engine"], world["workspace"]) as conn:
        _upload(conn, world["workspace"], "accepted", size=2_000_000)
        _upload(conn, world["workspace"], "rejected", error=MESSAGES["not_audio"])
        _upload(conn, world["workspace"], "completed")
    Flusher(world["engine"], health.RECORDER, every_s=60).flush()

    page = http.get("/api/admin/health", headers=world["owner"])
    assert page.status_code == 200, page.text
    body = page.json()
    browsers, uploads, api = body["browsers"], body["uploads"], body["api"]
    assert (browsers["unreachable"], browsers["offline"], browsers["accounts"]) == (2, 1, 1)
    assert browsers["closed_while_unreachable"] == 1 and browsers["short_share"] == 0.5
    assert browsers["accounts_top"][0]["email"] == "customer@example.test"
    assert (uploads["accepted"], uploads["refused"], uploads["waiting_for_check"]) == (1, 1, 1)
    assert uploads["refused_by_code"] == [{"code": "not_audio", "count": 1}]
    assert uploads["bytes_accepted"] == 2_000_000 and uploads["can_open"] is True
    assert api["measured"] and api["total"]["requests"] >= 1
    assert "account" in {group["group"] for group in api["groups"]}
    assert {rule["kind"] for rule in body["rules"]} == set(rules.KINDS)
    with transaction(world["engine"]) as conn:
        audited = conn.execute(sa.select(audit_events.c.metadata).where(
            audit_events.c.action == "admin.service_health.read")).scalars().all()
    assert audited and audited[-1]["accounts_named"] >= 1

    day = http.get("/api/admin/health?window=day", headers=world["operator"]).json()
    assert day["window"] == "day" and day["browsers"]["can_open"] is False
    assert day["browsers"]["accounts_top"][0]["email"] is None
    assert http.get("/api/admin/health?window=week", headers=world["owner"]).status_code == 422


def test_each_flag_turns_its_route_off(world):
    http = world["http"]
    flags.use("-cloud.connection_reports")
    try:
        refused = http.post("/api/account/connection-report", headers=world["customer"], json={
            "episodes": [{"kind": "offline", "lasted_ms": 1, "ended": "back"}]})
        assert (refused.status_code, refused.json()["code"]) == (403, "flag_off")
    finally:
        flags.use(None)
    flags.use("-admin.service_health")
    try:
        off = http.get("/api/admin/health", headers=world["owner"])
        assert (off.status_code, off.json()["code"]) == (403, "flag_off")
    finally:
        flags.use(None)


# --- the rules ----------------------------------------------------------------------------------


def _process(conn, now: float, *, memory: int | None = None, stopped: bool = False,
             seen_ago: float = 10.0, limit: int = 100 * 1024 * 1024) -> str:
    process_id = new_id()
    conn.execute(service_processes.insert().values(
        process_id=process_id, service="api", host="test", started_at=now - 600,
        last_seen_at=now - seen_ago, stopped_at=now - seen_ago if stopped else None,
        memory_limit_bytes=limit, gauges={"memory_bytes": memory}))
    return process_id


def _minute(conn, process_id: str, start: int, ms: float, count: int = 10) -> None:
    bucket = health.empty_bucket()
    group = bucket["g"].setdefault("account", health.empty_group())
    group["n"] = count
    group["h"][next(i for i, bound in enumerate(health.BOUNDS_MS) if ms <= bound)] = count
    conn.execute(service_health_buckets.insert().values(
        process_id=process_id, span=60, start=start, data=bucket, updated_at=start))


def test_the_rules_fire_on_memory_latency_restarts_and_browsers_and_alert_once(sqlite_engine):
    with transaction(sqlite_engine) as conn:
        now = db_now(conn)
        quiet = {rule.kind: rule.state for rule in rules.evaluate(conn, now)}
        assert quiet == {rules.MEMORY: "unknown", rules.LATENCY: "unknown",
                         rules.RESTARTS: "ok", rules.BROWSERS: "ok"}
        live = _process(conn, now, memory=90 * 1024 * 1024)
        current = int(now // 60) * 60
        for back in range(1, 6):
            _minute(conn, live, current - back * 60, 8_000)
        for _ in range(3):
            _process(conn, now, seen_ago=600)  # ended without a clean stop
        _process(conn, now, stopped=True, seen_ago=600)  # a deploy: not counted
        conn.execute(connection_episodes.insert(), [
            {"id": new_id(), "workspace_id": new_id(), "kind": "unreachable", "lasted_ms": 3_000,
             "ended": "back", "ended_at": now - 30} for _ in range(20)])
        found = {rule.kind: rule for rule in rules.evaluate(conn, now)}
    assert {kind: rule.state for kind, rule in found.items()} == dict.fromkeys(rules.KINDS,
                                                                               "firing")
    assert "90%" in found[rules.MEMORY].value
    assert "3 ended without a clean stop" in found[rules.RESTARTS].value
    assert sorted(rules.watch(sqlite_engine, now)) == sorted(rules.KINDS)
    assert rules.watch(sqlite_engine, now + 60) == []  # once an hour per rule
    with transaction(sqlite_engine) as conn:
        kinds = conn.execute(sa.select(platform_alerts.c.kind)).scalars().all()
        conditions = rules.conditions(conn, now)
    assert sorted(kinds) == sorted(rules.KINDS)
    assert {c.key for c in conditions} == {"service:memory_high", "service:latency_high",
                                          "service:restarts", "service:browsers_unreachable"}


def test_a_quiet_minute_keeps_the_latency_rule_from_firing(sqlite_engine):
    with transaction(sqlite_engine) as conn:
        now = db_now(conn)
        live = _process(conn, now, memory=10 * 1024 * 1024)
        current = int(now // 60) * 60
        for back in range(1, 6):
            _minute(conn, live, current - back * 60, 8_000, count=10 if back != 3 else 2)
        latency = rules.latency_rule(conn, now)
        memory = rules.memory_rule(conn, now)
    assert latency.state == "ok" and "quiet" in latency.value
    assert memory.state == "ok"


def test_old_rows_are_dropped_by_the_watch_task(sqlite_engine):
    with transaction(sqlite_engine) as conn:
        now = db_now(conn)
        old = _process(conn, now, seen_ago=40 * 86_400, stopped=True)
        _minute(conn, old, int(now - 10 * 86_400) // 60 * 60, 100)
        conn.execute(connection_episodes.insert().values(
            id=new_id(), workspace_id=new_id(), kind="offline", lasted_ms=1, ended="back",
            ended_at=now - 31 * 86_400))
    rules.watch(sqlite_engine, now)
    with transaction(sqlite_engine) as conn:
        for table in (service_processes, service_health_buckets, connection_episodes):
            assert conn.execute(sa.select(sa.func.count()).select_from(table)).scalar_one() == 0


# --- PostgreSQL: the workspace policy on the reports ---------------------------------------------


def test_a_workspace_reads_only_its_own_connection_reports(postgres_engine):
    a, b = new_id(), new_id()
    with transaction(postgres_engine) as conn:
        conn.execute(connection_episodes.insert(), [
            {"id": new_id(), "workspace_id": workspace, "kind": "unreachable", "lasted_ms": 1,
             "ended": "back", "ended_at": 1.0} for workspace in (a, b)])
    with transaction(postgres_engine, a) as conn:
        seen = conn.execute(sa.select(connection_episodes.c.workspace_id)).scalars().all()
        assert conn.execute(connection_episodes.delete()).rowcount == 1
    assert seen == [a]
    with pytest.raises(sa.exc.ProgrammingError):
        with transaction(postgres_engine, a) as conn:
            conn.execute(connection_episodes.insert().values(
                id=new_id(), workspace_id=b, kind="offline", lasted_ms=1, ended="back",
                ended_at=1.0))
    with transaction(postgres_engine) as conn:
        left = conn.execute(sa.select(connection_episodes.c.workspace_id)).scalars().all()
    assert left == [b]
