"""One mix plan at a time per account, and none outlives its browser's wait
(`cloud_brain.plan_runs`, `planner_core.stop`, flag `cloud.one_plan_at_a_time`).

On staging (2026-12-01) a big plan ran for tens of seconds on the API's half CPU; the browser gave
up at 45 s, and each "try again" planned beside the abandoned plans, which kept running. Synthetic
songs only.
"""

from __future__ import annotations

import re
import threading
import time
from pathlib import Path

import pytest
from brain_helpers import song_info
from fastapi import HTTPException

from selecta import flags
from selecta.cloud_brain import plan_runs
from selecta.planner_core import stop as plan_stop
from selecta.planner_core.beam import plan_set

ROOT = Path(__file__).resolve().parents[1]


def _planning_until_stopped(account: str, outcome: list, started: threading.Event, **kw) -> None:
    """A stand-in plan: checks between "songs" until asked to stop, as plan_set does."""
    try:
        with plan_runs.one_at_a_time(account, **kw):
            started.set()
            for _ in range(500):
                plan_stop.check()
                time.sleep(0.01)
        outcome.append("finished")
    except HTTPException as answer:
        outcome.append(answer)


def _start(account: str, **kw) -> tuple[threading.Thread, list, threading.Event]:
    outcome: list = []
    started = threading.Event()
    thread = threading.Thread(target=_planning_until_stopped, args=(account, outcome, started),
                              kwargs=kw, daemon=True)
    thread.start()
    assert started.wait(5)
    return thread, outcome, started


def test_a_new_plan_for_the_account_stops_the_one_it_had_running():
    first, outcome, _ = _start("acct-a")
    with plan_runs.one_at_a_time("acct-a"):
        first.join(5)
        assert plan_runs.running("acct-a")
    assert not first.is_alive()
    [answer] = outcome
    assert answer.status_code == 409 and answer.detail["code"] == "plan_replaced"
    assert not plan_runs.running("acct-a")


def test_another_accounts_plan_is_left_running_and_the_next_waits_its_turn():
    """One plan runs at a time in the process (T-20261201-beac): another account's plan is not
    stopped, and the new one starts once it ends."""
    first, outcome, _ = _start("acct-b")
    with plan_runs.one_at_a_time("acct-c"):
        assert not first.is_alive() and outcome == ["finished"]
    assert not plan_runs.running("acct-c")


def test_a_plan_waiting_its_turn_still_stops_when_replaced_or_out_of_time():
    first, outcome, _ = _start("acct-e")
    waiting: list = []
    started = threading.Event()
    thread = threading.Thread(target=_planning_until_stopped,
                              args=("acct-f", waiting, started), daemon=True)
    thread.start()
    time.sleep(0.3)
    assert not started.is_set()  # still waiting for acct-e's plan
    with pytest.raises(HTTPException) as late:
        with plan_runs.one_at_a_time("acct-g", most_s=0.2):
            pass
    assert late.value.detail["code"] == "planning_too_long"
    with plan_runs.one_at_a_time("acct-e"):  # replaces acct-e's plan, then takes its turn
        first.join(5)
    thread.join(10)  # acct-f's plan had waited, and runs once the turn is free
    assert outcome[0].detail["code"] == "plan_replaced"
    assert waiting == ["finished"]


def test_a_plan_stops_once_its_browser_has_given_up():
    thread, outcome, _ = _start("acct-d", most_s=0.05)
    thread.join(5)
    [answer] = outcome
    assert answer.status_code == 503 and answer.detail["code"] == "planning_too_long"
    assert not plan_runs.running("acct-d")


def test_the_planner_stops_between_songs_and_plans_as_before_without_a_stop():
    songs = [song_info(i, i, title=f"Song {i}", artist=f"Artist {i}", bpm=120.0 + i % 3)
             for i in range(1, 9)]
    asked = plan_stop.Stop()
    asked.ask(plan_stop.REPLACED)
    with plan_stop.watching(asked), pytest.raises(plan_stop.PlanStopped) as stopped:
        plan_set(songs, songs[0].id, count=6, seed=1)
    assert stopped.value.reason == plan_stop.REPLACED
    with plan_stop.watching(plan_stop.Stop()):
        planned = plan_set(songs, songs[0].id, count=6, seed=1)
    assert [item.song.id for item in planned] == [
        item.song.id for item in plan_set(songs, songs[0].id, count=6, seed=1)
    ]


def test_with_the_flag_off_every_plan_runs_to_its_end():
    flags.use(f"-{plan_runs.FLAG}")
    try:
        thread, outcome, _ = _start("acct-e", most_s=0.0)
        with plan_runs.one_at_a_time("acct-e") as stop:
            assert stop is None
        thread.join(15)
        assert outcome == ["finished"]
    finally:
        flags.use(None)


def test_a_plan_is_stopped_when_the_browser_stops_waiting_for_it():
    """PLAN_MOST_S is the browser's own wait (ORDER_WITHIN_MS): shorter would stop plans someone
    still waits for, longer would keep planning for nobody."""
    source = (ROOT / "web/src/cloud/accountOrder.ts").read_text(encoding="utf-8")
    [within_ms] = re.findall(r"export const ORDER_WITHIN_MS = ([\d_]+);", source)
    assert int(within_ms.replace("_", "")) == plan_runs.PLAN_MOST_S * 1000
