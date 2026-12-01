"""Workers on Modal are function calls the leader starts, and they leave by themselves (ADR-0396).

A Modal function's body (the worker loop) runs only for a call, so `ModalLauncher` starts one
call per missing worker and never stops one. Checked here with a fake Modal: a start in flight
is never started twice, Modal's own count survives a new leader, a start that dies at once is
reported with its reason and retried slowly, a pool the licence register blocks is never
touched, and the environment reaches the lookup. Then the worker's side: it leaves when idle,
stops claiming before its host's time limit, and ends when the gateway says stop.
"""

from __future__ import annotations

import sys
import threading
import time
import types

import httpx
import pytest

from selecta.scheduling.policy import WorkerCaps
from selecta.work import autoscale_leader, modal_launcher
from selecta.work.autoscale import Launch
from selecta.work.modal_launcher import RETRY_S, START_BATCH, START_GRACE_S, ModalLauncher
from selecta.workers import cloud
from selecta.workers.remote import RemoteWorkerClient
from selecta.workers.runner import WorkerRunner

CPU = Launch("modal", cpu=4, memory_mb=8192, cost_per_hour_usd=1.0)
T4 = Launch("modal", cpu=4, memory_mb=16384, cost_per_hour_usd=2.0, gpu="T4")
SLOW_CPU = Launch("modal", cpu=8, memory_mb=16384, cost_per_hour_usd=1.0, speed_factor=0.5)


class Call:
    """One spawned call: running, ended by itself (None), or ended with an error."""

    def __init__(self, outcome="running"):
        self.outcome = outcome

    def get(self, timeout=None):
        assert timeout == 0  # the leader only ever polls
        if self.outcome == "running":
            raise TimeoutError
        if isinstance(self.outcome, BaseException):
            raise self.outcome
        return None


class FakeModal:
    def __init__(self):
        self.calls: dict[str, list[Call]] = {}
        self.lookups: list[str] = []
        self.backlog = 0
        self.elsewhere = 0
        """Calls running that this leader did not start (an earlier leader's)."""
        self.late = False
        """Modal's count doesn't show this leader's starts yet."""
        self.next_outcome: object = "running"
        self.fail: Exception | None = None

    def started(self, name: str) -> int:
        return len(self.calls.get(name, []))

    def __call__(self, app, name):
        modal = self
        self.lookups.append(name)

        class Function:
            def get_current_stats(self):
                if modal.fail is not None:
                    raise modal.fail
                own = sum(call.outcome == "running" for call in modal.calls.get(name, []))
                return types.SimpleNamespace(
                    backlog=modal.backlog,
                    num_running_inputs=modal.elsewhere + (0 if modal.late else own),
                    num_total_runners=0,
                    input_headroom=0,
                )

            def spawn(self):
                call = Call(modal.next_outcome)
                modal.calls.setdefault(name, []).append(call)
                return call

        return Function()


class Clock:
    def __init__(self):
        self.now = 1_000.0

    def __call__(self) -> float:
        return self.now


def _launcher(fake, clock=None, **options) -> ModalLauncher:
    return ModalLauncher("selecta", "id", "secret", lookup=fake, clock=clock or Clock(), **options)


def test_modal_does_nothing_unless_configured():
    fake = FakeModal()
    launcher = ModalLauncher(lookup=fake)
    assert not launcher.configured
    launcher.scale("cpu-heavy", 3, CPU, fallback=False)
    assert fake.lookups == []
    assert isinstance(autoscale_leader.maintenance_task(None, env={}), str)


def test_wanting_workers_starts_one_call_each_and_never_the_same_one_twice():
    fake, clock = FakeModal(), Clock()
    launcher = _launcher(fake, clock)
    launcher.scale("cpu-heavy", 3, CPU, fallback=False, live=0)
    assert fake.started("cpu_heavy") == 3
    for live in (0, 1, 3):  # slow to register, then registering: still the same three
        clock.now += 30
        launcher.scale("cpu-heavy", 3, CPU, fallback=False, live=live)
    assert fake.started("cpu_heavy") == 3
    clock.now += 30
    launcher.scale("cpu-heavy", 5, CPU, fallback=False, live=3)
    assert fake.started("cpu_heavy") == 5


def test_a_start_in_flight_counts_even_before_modal_reports_it():
    fake, clock = FakeModal(), Clock()
    fake.late = True
    launcher = _launcher(fake, clock)
    launcher.scale("cpu-heavy", 2, CPU, fallback=False, live=0)
    clock.now += 30
    launcher.scale("cpu-heavy", 2, CPU, fallback=False, live=0)
    clock.now += 30
    launcher.scale("cpu-heavy", 2, CPU, fallback=False, live=2)  # both registered
    clock.now += START_GRACE_S
    launcher.scale("cpu-heavy", 2, CPU, fallback=False, live=2)
    assert fake.started("cpu_heavy") == 2


def test_modals_own_count_stops_a_new_leader_starting_workers_again():
    fake = FakeModal()
    fake.elsewhere = 2  # started by the leader before this one, not registered yet
    launcher = _launcher(fake)
    launcher.scale("cpu-heavy", 2, CPU, fallback=False, live=0)
    assert fake.started("cpu_heavy") == 0
    launcher.scale("cpu-heavy", 3, CPU, fallback=False, live=0)
    assert fake.started("cpu_heavy") == 1


def test_no_more_start_while_modal_has_starts_waiting_and_only_a_batch_a_pass():
    fake, clock = FakeModal(), Clock()
    launcher = _launcher(fake, clock)
    launcher.scale("cpu-heavy", 30, CPU, fallback=False, live=0)
    assert fake.started("cpu_heavy") == START_BATCH
    fake.backlog = 2  # the function is at its container limit: two starts wait
    clock.now += 30
    launcher.scale("cpu-heavy", 30, CPU, fallback=False, live=2)
    assert fake.started("cpu_heavy") == START_BATCH


def test_wanting_fewer_workers_stops_nothing():
    fake, clock = FakeModal(), Clock()
    launcher = _launcher(fake, clock)
    launcher.scale("cpu-heavy", 3, CPU, fallback=False, live=0)
    clock.now += 30
    launcher.scale("cpu-heavy", 0, CPU, fallback=False, live=3)  # the fake has no cancel at all
    assert [call.outcome for call in fake.calls["cpu_heavy"]] == ["running"] * 3


def test_a_start_that_dies_at_once_is_reported_with_its_reason_and_retried_slowly():
    fake, clock = FakeModal(), Clock()
    launcher = _launcher(fake, clock, environment="staging")
    fake.next_outcome = RuntimeError("This worker's engine build a1 differs from the gateway's")
    launcher.scale("cpu-heavy", 1, CPU, fallback=False, live=0)
    clock.now += 30
    with pytest.raises(RuntimeError, match="stopped at once.*engine build") as first:
        launcher.scale("cpu-heavy", 1, CPU, fallback=False, live=0)
    assert "environment staging" in str(first.value) and "cpu_heavy" in str(first.value)
    clock.now += 30
    with pytest.raises(RuntimeError) as again:  # the same words, so it is logged once
        launcher.scale("cpu-heavy", 1, CPU, fallback=False, live=0)
    assert str(again.value) == str(first.value)
    assert fake.started("cpu_heavy") == 1  # nothing started while it waits
    fake.next_outcome = "running"
    clock.now += RETRY_S[0]
    with pytest.raises(RuntimeError):  # tried again, still failing until a worker registers
        launcher.scale("cpu-heavy", 1, CPU, fallback=False, live=0)
    assert fake.started("cpu_heavy") == 2
    clock.now += 30
    launcher.scale("cpu-heavy", 1, CPU, fallback=False, live=1)
    assert fake.started("cpu_heavy") == 2


def test_a_worker_that_exits_does_not_take_the_leader_with_it():
    fake, clock = FakeModal(), Clock()
    launcher = _launcher(fake, clock)
    fake.next_outcome = SystemExit("refused")  # Modal hands a remote SystemExit back as raised
    launcher.scale("cpu-heavy", 1, CPU, fallback=False, live=0)
    clock.now += 30
    with pytest.raises(RuntimeError, match="stopped at once: SystemExit: refused"):
        launcher.scale("cpu-heavy", 1, CPU, fallback=False, live=0)


def test_a_worker_that_left_by_itself_is_not_a_failure():
    fake, clock = FakeModal(), Clock()
    launcher = _launcher(fake, clock)
    launcher.scale("cpu-heavy", 1, CPU, fallback=False, live=0)
    fake.calls["cpu_heavy"][0].outcome = None  # idle, it returned
    clock.now += 30
    launcher.scale("cpu-heavy", 0, CPU, fallback=False, live=1)
    clock.now += 30
    launcher.scale("cpu-heavy", 1, CPU, fallback=False, live=0)
    assert fake.started("cpu_heavy") == 2


def test_a_pool_the_licence_register_blocks_is_never_touched(monkeypatch):
    # Spleeter, the gpu pool's separator, is allowed (bf-tier3-spleeter-2026-12-01), so no pool
    # is blocked; a register that stopped allowing it blocks the pool again
    assert modal_launcher.POOL_MODELS == {"gpu": ("spleeter.4stems",)}
    assert modal_launcher.blocked_pools() == {}
    from selecta.modes import models

    monkeypatch.setattr(models, "allowed_in_cloud", lambda model_id: False)
    assert set(modal_launcher.blocked_pools()) == {"gpu"}
    fake = FakeModal()
    launcher = _launcher(fake)
    launcher.scale("gpu", 1, T4, fallback=False, live=0)
    launcher.scale("gpu", 1, SLOW_CPU, fallback=True, live=0)
    assert fake.lookups == [] and fake.calls == {}


def test_an_allowed_gpu_pool_starts_its_own_function_and_reports_no_capacity():
    fake = FakeModal()
    launcher = _launcher(fake, blocked={})
    launcher.scale("gpu", 1, SLOW_CPU, fallback=True, live=0)
    assert fake.started("gpu_stems_fallback") == 1 and fake.started("gpu_stems") == 0
    assert launcher.has_capacity("gpu", T4)
    fake.fail = RuntimeError("no capacity")
    with pytest.raises(RuntimeError, match="Modal can't start gpu_stems .*no capacity"):
        launcher.scale("gpu", 1, T4, fallback=False, live=0)
    assert not launcher.has_capacity("gpu", T4)
    fake.fail = None
    launcher.scale("gpu", 1, T4, fallback=False, live=0)
    assert launcher.has_capacity("gpu", T4)


def test_a_pool_without_a_modal_function_fails_loudly():
    launcher = _launcher(FakeModal())
    with pytest.raises(RuntimeError, match="No Modal function"):
        launcher.scale("cpu-heavy", 1, CPU, fallback=True)
    with pytest.raises(RuntimeError, match="No Modal function"):
        launcher.scale("nowhere", 1, CPU, fallback=False)


def test_modal_is_looked_up_in_its_environment_with_one_client_replaced_after_a_failure(
    monkeypatch,
):
    made, looked = [], []

    class Function:
        def __init__(self, client):
            self.client = client

        def get_current_stats(self):
            if self.client == "client-2":
                raise RuntimeError("connection lost")
            return types.SimpleNamespace(backlog=0, num_running_inputs=0)

        def spawn(self):
            return Call()

    def from_name(app, name, *, environment_name, client):
        looked.append((app, name, environment_name))
        return Function(client)

    fake = types.ModuleType("modal")
    fake.Client = types.SimpleNamespace(
        from_credentials=lambda token_id, secret: made.append((token_id, secret))
        or f"client-{len(made)}")
    fake.Function = types.SimpleNamespace(from_name=from_name)
    monkeypatch.setitem(sys.modules, "modal", fake)
    launcher = ModalLauncher.from_env({
        "SELECTA_MODAL_APP": "selecta-workers-staging", "SELECTA_MODAL_TOKEN_ID": "id",
        "SELECTA_MODAL_TOKEN_SECRET": "secret", "SELECTA_MODAL_ENVIRONMENT": " staging "})
    assert launcher.client_problem() is None
    launcher.scale("cpu-heavy", 1, CPU, fallback=False)
    launcher.scale("cpu-light", 1, CPU, fallback=False)
    assert made == [("id", "secret")]
    assert looked == [("selecta-workers-staging", "cpu_heavy", "staging"),
                      ("selecta-workers-staging", "cpu_light", "staging")]
    launcher._client = None
    with pytest.raises(RuntimeError, match="connection lost"):
        launcher.scale("export", 1, CPU, fallback=False)
    launcher.scale("export", 1, CPU, fallback=False)
    assert len(made) == 3
    unset = ModalLauncher.from_env({"SELECTA_MODAL_APP": "a", "SELECTA_MODAL_TOKEN_ID": "i",
                                    "SELECTA_MODAL_TOKEN_SECRET": "s"})
    assert unset.environment is None  # Modal's default environment, as before


# --- the worker's side ---------------------------------------------------------------------------


class IdleStore:
    config = types.SimpleNamespace(heartbeat_s=10.0)


def _runner(results: list, clock: Clock) -> WorkerRunner:
    runner = WorkerRunner(IdleStore(), WorkerCaps(pool="cpu-heavy", worker_id="w1"), {},
                          idle_s=0.001, clock=clock)

    def run_once():
        clock.now += 1.0
        return results.pop(0) if results else None

    runner.run_once = run_once
    return runner


def test_a_worker_leaves_when_its_pool_has_been_idle():
    clock = Clock()
    results = ["job", "job", None, "job"]  # work resets the idle time
    started = clock.now
    _runner(results, clock).serve(threading.Event(), idle_exit_s=5.0)
    assert results == [] and clock.now - started == 4 + 5


def test_a_worker_stops_claiming_before_its_time_is_up_however_busy():
    clock = Clock()
    results = ["job"] * 50
    _runner(results, clock).serve(threading.Event(), idle_exit_s=300.0, claim_for_s=10.0)
    assert len(results) == 40


def test_without_limits_a_worker_serves_until_stopped():
    clock, stop = Clock(), threading.Event()
    runner = _runner([], clock)
    polled = runner.run_once

    def run_once():
        if clock.now >= 1_050:
            stop.set()
        return polled()

    runner.run_once = run_once
    began = time.monotonic()
    runner.serve(stop)
    assert stop.is_set() and time.monotonic() - began < 5


def test_the_claim_window_leaves_room_for_the_pools_longest_job(monkeypatch):
    heavy = {"analyse.song": None, "seam.render": None}
    assert cloud.claim_window(heavy, 3_600.0) == 3_600 - 1_200 - cloud.LIFE_MARGIN_S
    assert cloud.claim_window({"export.render": None}, 3_600.0) == 3_600 - 1_800 - 120
    assert cloud.claim_window({"export.render": None}, 600.0) == cloud.MIN_CLAIM_S
    assert cloud.claim_window(heavy, None) is None
    monkeypatch.setenv("SELECTA_WORKER_IDLE_EXIT_S", "300")
    monkeypatch.setenv("SELECTA_WORKER_MAX_LIFE_S", "soon")
    assert cloud._seconds("SELECTA_WORKER_IDLE_EXIT_S") == 300.0
    assert cloud._seconds("SELECTA_WORKER_MAX_LIFE_S") is None
    monkeypatch.setenv("SELECTA_WORKER_IDLE_EXIT_S", "0")
    assert cloud._seconds("SELECTA_WORKER_IDLE_EXIT_S") is None


def test_a_stop_from_the_gateway_reaches_the_worker_loop():
    answers = [{"claim": None}, {"claim": None, "stop": True}]
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json=answers.pop(0)))
    caps = WorkerCaps(pool="cpu-heavy")
    client = RemoteWorkerClient("https://gateway.test", "w1", "cpu-heavy", "token",
                                time.time() + 900, caps, api_transport=transport)
    stop = threading.Event()
    client.dismissed = stop  # as `workers.cloud.main` wires it
    assert client.claim("cpu-heavy", client.caps) is None and not stop.is_set()
    assert client.claim("cpu-heavy", client.caps) is None and stop.is_set()
    client.close()
