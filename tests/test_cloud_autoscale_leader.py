"""The maintenance leader sizes the pools and tells the launcher (ADR-0396, SC-0396-03).

A fake launcher stands in for Modal: the tick reads the queue, live workers and listeners from the
database, decides with `autoscale.decide`, records alerts and scales, telling the launcher how
many workers are live. A pool held below its live workers (a spend ceiling, a staff request)
has the surplus dismissed; a failure to scale is logged once; a pool the licence register blocks
is left out. `ModalLauncher` itself is checked in `tests/test_cloud_modal_workers.py`.
Runs on SQLite and PostgreSQL.
"""

from __future__ import annotations

import sys
import types

import pytest
from test_cloud_jobs_support import make_store

from selecta import maintain
from selecta.admin import alerts
from selecta.persistence import transaction
from selecta.playback.schema import playback_sessions
from selecta.storage.schema import assets
from selecta.work import autoscale, autoscale_leader
from selecta.work.autoscale import Launch, PoolConfig
from selecta.work.enqueue import JobSpec
from selecta.work.schema import workers

NOW = 1_800_000_000.0
CPU = Launch("modal", cpu=4, memory_mb=8192, cost_per_hour_usd=1.0)
T4 = Launch("modal", cpu=4, memory_mb=16384, cost_per_hour_usd=2.0, gpu="T4")
SLOW_CPU = Launch("modal", cpu=8, memory_mb=16384, cost_per_hour_usd=1.0, speed_factor=0.5)


def _pool(name: str, **values) -> PoolConfig:
    base = dict(
        min_workers=0,
        max_workers=4,
        slots_per_worker=1,
        target_drain_s=10.0,
        p95_wait_target_s=600.0,
        daily_spend_ceiling_usd=1_000.0,
        primary=CPU,
    )
    return PoolConfig(name=name, **{**base, **values})


POOLS = {
    "cpu-heavy": _pool("cpu-heavy", warm_while_listening=True),
    "gpu": _pool("gpu", primary=T4, fallback=SLOW_CPU),
}


class FakeLauncher:
    def __init__(self, gpus: bool = True):
        self.gpus = gpus
        self.scaled: list[tuple[str, int, bool]] = []
        self.live: dict[str, int] = {}

    def has_capacity(self, pool, launch):
        return self.gpus or not launch.gpu

    def scale(self, pool, workers, launch, *, fallback, live=0):
        self.scaled.append((pool, workers, fallback))
        self.live[pool] = live


def _workers(engine, pool: str, n: int, now: float = NOW) -> None:
    with transaction(engine) as conn:
        for number in range(n):
            conn.execute(workers.insert().values(
                id=f"{pool}-{number}", pool=pool, capabilities={},
                registered_at=now + number, last_seen_at=now))


def _draining(engine) -> set[str]:
    with transaction(engine) as conn:
        return set(conn.execute(
            workers.select().with_only_columns(workers.c.id).where(workers.c.draining)).scalars())


def _work(engine, job_type: str, seconds: float, n: int) -> None:
    store = make_store(engine)
    for i in range(n):
        store.enqueue(
            JobSpec("ws-a", job_type, idempotency_key=f"{job_type}-{i}", est_cost_s=seconds)
        )


def test_the_tick_sizes_each_pool_from_its_queue(cloud_engine):
    _work(cloud_engine, "analyse.song", 10.0, 3)
    _work(cloud_engine, "stems.window", 5.0, 2)
    launcher = FakeLauncher()
    decided = autoscale_leader.tick(cloud_engine, POOLS, launcher, autoscale_leader.SpendMeter())
    assert {(d.pool, d.workers) for d in decided} == {("cpu-heavy", 3), ("gpu", 1)}
    assert sorted(launcher.scaled) == [("cpu-heavy", 3, False), ("gpu", 1, False)]


def test_no_gpu_capacity_moves_the_gpu_pool_to_its_fallback_and_alerts(cloud_engine):
    _work(cloud_engine, "stems.window", 5.0, 2)
    launcher = FakeLauncher(gpus=False)
    decided = autoscale_leader.tick(cloud_engine, POOLS, launcher, autoscale_leader.SpendMeter())
    gpu = next(d for d in decided if d.pool == "gpu")
    assert gpu.launch == SLOW_CPU and gpu.workers == 2  # half speed needs twice the workers
    assert ("gpu", 2, True) in launcher.scaled
    with transaction(cloud_engine) as conn:
        [alert] = alerts.recent(conn, kind=f"autoscale.{autoscale.ALERT_FALLBACK}")
    assert "fallback" in alert.summary


def test_a_listener_keeps_one_warm_worker_and_live_workers_are_counted(cloud_engine):
    with transaction(cloud_engine, "ws-a") as conn:
        conn.execute(
            playback_sessions.insert().values(
                workspace_id="ws-a",
                state="playing",
                song_index=0,
                offset_ms=0,
                seq=0,
                updated_at=NOW,
            )
        )
    with transaction(cloud_engine) as conn:
        # all their music is on their own devices: no worker could be asked for anything
        assert not autoscale_leader.someone_listening(conn, NOW)
    with transaction(cloud_engine, "ws-a") as conn:
        conn.execute(
            assets.insert().values(
                id="asset-a", workspace_id="ws-a", original_key="w/ws-a/one.flac", size=10,
                sha256="0" * 64, format="flac", created_at=NOW,
            )
        )
    with transaction(cloud_engine) as conn:
        for n, seen in enumerate((NOW, NOW - 5, NOW - 3_600)):
            conn.execute(
                workers.insert().values(
                    id=f"w{n}",
                    pool="cpu-heavy",
                    capabilities={},
                    registered_at=NOW,
                    last_seen_at=seen,
                )
            )
        assert autoscale_leader.live_workers(conn, NOW) == {"cpu-heavy": 2}
        assert autoscale_leader.someone_listening(conn, NOW)
    launcher = FakeLauncher()
    autoscale_leader.tick(cloud_engine, POOLS, launcher, autoscale_leader.SpendMeter(), now=NOW)
    assert ("cpu-heavy", 1, False) in launcher.scaled
    assert launcher.live == {"cpu-heavy": 2, "gpu": 0}  # the launcher starts only the missing


def test_the_spend_meter_charges_what_was_running_and_resets_each_day():
    meter = autoscale_leader.SpendMeter()
    assert meter.charge("gpu", NOW) == 0.0
    meter.set("gpu", NOW, 3, T4)
    assert meter.charge("gpu", NOW + 1_800) == pytest.approx(3.0)
    next_day = (NOW // 86_400 + 1) * 86_400 + 60
    meter.set("gpu", next_day - 60, 3, T4)
    assert meter.charge("gpu", next_day) == pytest.approx(0.1)


def test_workers_still_running_are_charged_though_none_are_wanted(cloud_engine):
    """A worker idles up to five minutes before it leaves, billed all the while: the meter
    charges what is running when that is more than the leader wants (T-20261129-6848)."""
    with transaction(cloud_engine) as conn:
        for n in range(2):
            conn.execute(workers.insert().values(
                id=f"w{n}", pool="cpu-heavy", capabilities={}, registered_at=NOW,
                last_seen_at=NOW,
            ))
    meter = autoscale_leader.SpendMeter()
    pools = {"cpu-heavy": _pool("cpu-heavy")}
    [decision] = autoscale_leader.tick(cloud_engine, pools, FakeLauncher(), meter, now=NOW)
    assert decision.workers == 0
    assert meter.charge("cpu-heavy", NOW + 1_800) == pytest.approx(1.0)  # 2 x $1/h x 0.5 h


def test_the_spend_meter_never_charges_the_same_time_twice():
    # A failed scale skips `set`, so the next charge must still start where the last one ended.
    meter = autoscale_leader.SpendMeter()
    meter.set("gpu", NOW, 3, T4)
    assert meter.charge("gpu", NOW + 1_800) == pytest.approx(3.0)
    assert meter.charge("gpu", NOW + 3_600) == pytest.approx(6.0)


def test_one_pool_failing_to_scale_does_not_stop_the_others(cloud_engine, caplog):
    class Flaky(FakeLauncher):
        why = "provider down"

        def scale(self, pool, workers, launch, *, fallback, live=0):
            if pool == "cpu-heavy" and self.why:
                raise RuntimeError(self.why)
            super().scale(pool, workers, launch, fallback=fallback, live=live)

    launcher, said = Flaky(), {}
    meter = autoscale_leader.SpendMeter()
    with caplog.at_level("INFO"):
        autoscale_leader.tick(cloud_engine, POOLS, launcher, meter, said=said)
        assert launcher.scaled == [("gpu", 0, False)]
        assert "Couldn't scale the cpu-heavy pool: provider down" in caplog.text
        # Staging once logged the same failure every 30 seconds: say it once, then stay quiet
        # until the reason changes or the pool scales again.
        for _ in range(3):
            autoscale_leader.tick(cloud_engine, POOLS, launcher, meter, said=said)
        assert caplog.text.count("Couldn't scale the cpu-heavy pool") == 1
        launcher.why = "no such function"
        autoscale_leader.tick(cloud_engine, POOLS, launcher, meter, said=said)
        assert caplog.text.count("Couldn't scale the cpu-heavy pool") == 2
        launcher.why = ""
        autoscale_leader.tick(cloud_engine, POOLS, launcher, meter, said=said)
        autoscale_leader.tick(cloud_engine, POOLS, launcher, meter, said=said)
    assert caplog.text.count("The cpu-heavy pool scales again") == 1 and said == {}
    assert all(record.levelname != "ERROR" for record in caplog.records)


def test_a_pool_held_by_its_spend_ceiling_dismisses_its_surplus_workers(cloud_engine):
    _work(cloud_engine, "analyse.song", 10.0, 3)
    _workers(cloud_engine, "cpu-heavy", 3)
    # $1 an hour a worker and $1.50 left today: the ceiling pays for one worker, not three.
    pools = {"cpu-heavy": _pool("cpu-heavy", daily_spend_ceiling_usd=1.5)}
    launcher = FakeLauncher()
    [decision] = autoscale_leader.tick(
        cloud_engine, pools, launcher, autoscale_leader.SpendMeter(), now=NOW)
    assert decision.workers == 1
    assert _draining(cloud_engine) == {"cpu-heavy-1", "cpu-heavy-2"}  # the newest go
    assert launcher.live == {"cpu-heavy": 1}


def test_a_staff_stop_dismisses_every_worker_and_falling_demand_dismisses_none(
    cloud_engine, monkeypatch
):
    from selecta.admin import state as admin_state

    _workers(cloud_engine, "cpu-heavy", 2)
    pools = {"cpu-heavy": _pool("cpu-heavy")}
    launcher, meter = FakeLauncher(), autoscale_leader.SpendMeter()
    [decision] = autoscale_leader.tick(cloud_engine, pools, launcher, meter, now=NOW)
    assert decision.workers == 0 and _draining(cloud_engine) == set()  # idle workers just leave
    monkeypatch.setattr(admin_state, "scale_requests", lambda conn, now: {"cpu-heavy": 0})
    autoscale_leader.tick(cloud_engine, pools, launcher, meter, now=NOW)
    assert _draining(cloud_engine) == {"cpu-heavy-0", "cpu-heavy-1"}


def test_the_gpu_pool_is_left_out_while_the_licence_register_blocks_its_separator(
    cloud_engine, monkeypatch, caplog
):
    """Staging once tried to start a T4 every 30 seconds because someone was listening."""
    _work(cloud_engine, "stems.window", 5.0, 2)
    monkeypatch.setattr(autoscale_leader, "blocked_pools", lambda: {
        "gpu": "the licence register doesn't allow spleeter.4stems in Cloud"})
    with transaction(cloud_engine, "ws-a") as conn:
        conn.execute(playback_sessions.insert().values(
            workspace_id="ws-a", state="playing", song_index=0, offset_ms=0, seq=0,
            updated_at=4_000_000_000.0))
    launcher = FakeLauncher()
    monkeypatch.setattr(autoscale_leader, "_flag_on", lambda: True)
    with caplog.at_level("INFO"):
        task = autoscale_leader.maintenance_task(cloud_engine, env={}, launcher=launcher)
        assert caplog.text.count("The gpu pool is not scaled in this build") == 1
        caplog.clear()
        sized = dict(task.run(None))
        task.run(None)
    assert "gpu" not in sized and "gpu" not in {pool for pool, _, _ in launcher.scaled}
    assert "gpu" not in caplog.text
    # and when the register allows it, the pool is scaled like any other
    monkeypatch.setattr(autoscale_leader, "blocked_pools", dict)
    allowed = autoscale_leader.maintenance_task(cloud_engine, env={}, launcher=launcher)
    assert "gpu" in dict(allowed.run(None))


def test_the_maintenance_leader_runs_the_tick_behind_its_flag(cloud_engine, monkeypatch):
    _work(cloud_engine, "analyse.song", 100.0, 1)
    launcher = FakeLauncher()
    task = autoscale_leader.maintenance_task(cloud_engine, env={}, launcher=launcher)
    assert task.name == "autoscale" and task.every_s == autoscale_leader.TICK_S
    monkeypatch.setattr(autoscale_leader, "_flag_on", lambda: False)
    assert task.run(None) == 0 and launcher.scaled == []
    monkeypatch.setattr(autoscale_leader, "_flag_on", lambda: True)
    assert ("cpu-heavy", 1) in task.run(None)


MODAL = {
    "SELECTA_MODAL_APP": "selecta",
    "SELECTA_MODAL_TOKEN_ID": "id",
    "SELECTA_MODAL_TOKEN_SECRET": "secret",
}


def test_a_missing_modal_client_turns_the_task_off_with_the_reason(sqlite_engine, monkeypatch):
    """Staging once logged "No module named 'modal'" every 30 seconds: say it once, at start."""
    monkeypatch.setitem(sys.modules, "modal", None)  # makes `import modal` raise ImportError
    reason = autoscale_leader.maintenance_task(sqlite_engine, env=MODAL)
    assert isinstance(reason, str)
    assert "autoscale extra" in reason and "modal client is missing" in reason
    plan = maintain.cloud_plan(sqlite_engine, env=MODAL)
    assert "autoscale" not in {task.name for task in plan.tasks}
    assert "autoscale extra" in plan.disabled["autoscale"]


def test_an_unconfigured_launcher_never_imports_modal(monkeypatch):
    monkeypatch.setitem(sys.modules, "modal", None)
    assert autoscale_leader.maintenance_task(None, env={}).startswith("set SELECTA_MODAL_APP")
    autoscale_leader.ModalLauncher().scale("cpu-heavy", 1, CPU, fallback=False)


def test_a_configured_modal_launcher_registers_the_task(sqlite_engine, monkeypatch):
    monkeypatch.setitem(sys.modules, "modal", types.ModuleType("modal"))
    env = {
        "SELECTA_MODAL_APP": "selecta",
        "SELECTA_MODAL_TOKEN_ID": "id",
        "SELECTA_MODAL_TOKEN_SECRET": "secret",
    }
    plan = maintain.cloud_plan(sqlite_engine, env=env)
    assert "autoscale" in {task.name for task in plan.tasks}
    assert "autoscale" not in plan.disabled
