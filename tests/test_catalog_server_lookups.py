"""Catalogue lookups run on the maintenance service, never on a fleet worker (T-20261125-cf58).

A `catalog.lookup` needs the database and the server's storage. A Modal worker has neither and
may reach only the storage hosts, so the Cloud worker registers no handler for it, the
autoscaler leaves it out of the cpu-light pool's work, and `selecta maintain` claims it.
"""

from __future__ import annotations

from types import SimpleNamespace

from test_cloud_jobs_support import make_store

from selecta import maintain_hosted
from selecta.catalog import server_lookups, service
from selecta.persistence import transaction
from selecta.work import autoscale, autoscale_leader
from selecta.work.catalogue import CPU_LIGHT, SERVER_JOBS
from selecta.work.enqueue import JobSpec
from selecta.work.model import JobState
from selecta.workers import cloud

pytest_plugins = ("cloud_db",)


def test_no_cloud_worker_registers_a_server_job():
    assert SERVER_JOBS == {"catalog.lookup"}
    for pool in ("cpu-light", "cpu-heavy", "export", "gpu"):
        assert not set(cloud.handlers_for(pool, "ffmpeg")) & SERVER_JOBS, pool


def test_the_autoscaler_does_not_size_a_pool_for_server_jobs(cloud_engine):
    store = make_store(cloud_engine)
    store.enqueue(JobSpec("w1", "catalog.lookup", input_ref={"key": "k" * 64}))
    with transaction(cloud_engine) as conn:
        assert autoscale.outstanding_work_seconds(conn).get(CPU_LIGHT, 0.0) == 0.0
        assert CPU_LIGHT not in autoscale_leader.p95_wait_seconds(conn, 4_000_000_000.0)
    store.enqueue(JobSpec("w1", "play.proxy", input_ref={"song": "s1"}))
    with transaction(cloud_engine) as conn:
        assert autoscale.outstanding_work_seconds(conn)[CPU_LIGHT] > 0


def test_the_maintenance_service_runs_lookups_and_leaves_other_jobs(cloud_engine, monkeypatch):
    store = make_store(cloud_engine)
    lookup = store.enqueue(JobSpec("w1", "catalog.lookup", input_ref={"key": "k" * 64})).job
    proxy = store.enqueue(JobSpec("w1", "play.proxy", input_ref={"song": "s1"})).job
    ran: list[str] = []

    def run_job(engine, job):
        assert engine is cloud_engine
        ran.append(job.id)
        return {"outcome": "matched"}

    monkeypatch.setattr(service, "run_job", run_job)
    lookups = server_lookups.ServerLookups(cloud_engine, lambda: store)

    assert lookups.drain() == 1
    assert ran == [lookup.id]
    assert store.job(lookup.id).state == JobState.SUCCEEDED
    assert store.job(proxy.id).state == JobState.QUEUED  # a cpu-light worker's job, untouched
    assert lookups.drain() == 0


def test_a_run_stops_claiming_when_its_budget_is_spent(cloud_engine, monkeypatch):
    store = make_store(cloud_engine)
    for n in range(3):
        store.enqueue(JobSpec(f"w{n}", "catalog.lookup", input_ref={"key": str(n) * 64}))
    monkeypatch.setattr(service, "run_job", lambda engine, job: {})
    ticks = iter([0.0, 0.0, 30.0, 61.0, 61.0])
    lookups = server_lookups.ServerLookups(cloud_engine, lambda: store,
                                           clock=lambda: next(ticks))
    assert lookups.drain() == 2


def test_the_maintenance_service_registers_the_task_only_with_storage(cloud_engine):
    plan = SimpleNamespace(tasks=[], disabled={})
    maintain_hosted.add_tasks(cloud_engine, {}, plan)
    assert "set SELECTA_R2_ACCOUNT_ID" in plan.disabled[server_lookups.TASK_NAME]
    plan = SimpleNamespace(tasks=[], disabled={})
    maintain_hosted.add_tasks(cloud_engine, dict.fromkeys(maintain_hosted.R2_ENV, "x"), plan)
    (task,) = [task for task in plan.tasks if task.name == server_lookups.TASK_NAME]
    assert task.every_s == server_lookups.EVERY_S
