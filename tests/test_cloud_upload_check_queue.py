"""Upload checks take turns (`storage.upload_check_queue`).

Each check runs in its own child process of 43 to 50 MB, and before this every request thread
could start one, so a burst of finished uploads ran a 512 MB API instance out of memory. These
hold what the queue promises: never more children at once than the setting, a wait instead of a
refusal while a turn is coming, a 429 the uploader asks again after when it is not, no verdict
on the file from being busy, and the old behaviour with the flag off.
"""

from __future__ import annotations

import threading
import time

import pytest
import sqlalchemy as sa
from support.cloud_upload_api import (
    HEADERS,
    ClosingS3,
    _cloud_app,
    _plan,
    _send,
    fixture_the_api_checks_uploads,  # noqa: F401
)
from upload_hostile_files import GOOD

from selecta import flags
from selecta.storage import api as upload_api
from selecta.storage import sandbox
from selecta.storage.audio_check import Rejected
from selecta.storage.schema import assets as assets_table
from selecta.storage.schema import upload_sessions


class _Children:
    """Stands in for the child process: counts how many run at the same moment."""

    def __init__(self, seconds: float) -> None:
        self.seconds = seconds
        self.running = 0
        self.most = 0
        self.lock = threading.Lock()

    def __call__(self, path, limits, command=None) -> dict:
        with self.lock:
            self.running += 1
            self.most = max(self.most, self.running)
        time.sleep(self.seconds)
        with self.lock:
            self.running -= 1
        return {"ok": False, "code": "bad_header"}


def _check_many(path, count: int) -> list[str]:
    """Run `count` checks at once; what each ended as."""
    ends: list[str] = []

    def one() -> None:
        try:
            sandbox.probe_in_sandbox(path)
        except Rejected as refused:
            ends.append(refused.code)
        except sandbox.Busy:
            ends.append("busy")

    threads = [threading.Thread(target=one) for _ in range(count)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
    return ends


@pytest.fixture
def song(tmp_path):
    return GOOD["flac"](tmp_path / "song.flac")


def test_the_default_is_three_and_a_bad_setting_is_the_default(monkeypatch):
    assert sandbox.checks_at_once() == 3
    for bad in ("many", "-2", "nan", ""):
        monkeypatch.setenv(sandbox.CHECKS_AT_ONCE_ENV, bad)
        assert sandbox.checks_at_once() == 3
    monkeypatch.setenv(sandbox.CHECKS_AT_ONCE_ENV, "5")
    assert sandbox.checks_at_once() == 5
    monkeypatch.setenv(sandbox.CHECK_WAIT_ENV, "soon")
    assert sandbox.check_wait_s() == sandbox.DEFAULT_CHECK_WAIT_S


def test_no_more_children_run_at_once_than_the_setting_and_the_rest_wait(monkeypatch, song):
    children = _Children(0.05)
    monkeypatch.setattr(sandbox, "run_child", children)
    monkeypatch.setenv(sandbox.CHECKS_AT_ONCE_ENV, "2")

    ends = _check_many(song, 10)

    assert children.most == 2
    # every one of them was checked: waiting changed no answer
    assert ends == ["bad_header"] * 10


def test_a_check_that_never_gets_a_turn_is_busy_and_says_nothing_of_the_file(monkeypatch, song):
    children = _Children(0.6)
    monkeypatch.setattr(sandbox, "run_child", children)
    monkeypatch.setenv(sandbox.CHECKS_AT_ONCE_ENV, "1")
    monkeypatch.setenv(sandbox.CHECK_WAIT_ENV, "0.05")

    ends = _check_many(song, 3)

    assert children.most == 1
    assert sorted(ends) == ["bad_header", "busy", "busy"]
    assert not issubclass(sandbox.Busy, Rejected)


def test_a_slot_is_given_back_when_the_check_raises(monkeypatch, song):
    monkeypatch.setenv(sandbox.CHECKS_AT_ONCE_ENV, "1")
    monkeypatch.setenv(sandbox.CHECK_WAIT_ENV, "0.05")

    def crash(path, limits, command=None):
        raise RuntimeError("the child could not start")

    monkeypatch.setattr(sandbox, "run_child", crash)
    for _ in range(3):
        with pytest.raises(RuntimeError):
            sandbox.probe_in_sandbox(song)


def test_with_the_flag_off_nothing_waits(monkeypatch, song):
    flags.use(f"-storage.upload_check_worker -{sandbox.QUEUE_FLAG}")
    assert sandbox.checks_at_once() == 0
    children = _Children(0.2)
    monkeypatch.setattr(sandbox, "run_child", children)
    monkeypatch.setenv(sandbox.CHECKS_AT_ONCE_ENV, "1")
    monkeypatch.setenv(sandbox.CHECK_WAIT_ENV, "0")

    ends = _check_many(song, 6)

    assert ends == ["bad_header"] * 6
    assert children.most > 1


def test_a_busy_complete_answers_429_and_the_same_call_later_keeps_the_file(
    cloud_engine, tmp_path, monkeypatch
):
    monkeypatch.setenv(sandbox.CHECKS_AT_ONCE_ENV, "1")
    monkeypatch.setenv(sandbox.CHECK_WAIT_ENV, "0.05")
    data = GOOD["flac"](tmp_path / "b.flac").read_bytes()
    objects = ClosingS3()
    with _cloud_app(cloud_engine, objects, probe=upload_api._probe_audio) as client:
        (planned,) = _plan(client, {"name": "b.flac", "size": len(data)})
        session_id = planned["session"]["id"]
        _send(objects, data)
        with sandbox.check_slot():  # another upload's check holds the only slot
            busy = client.post(f"/api/uploads/{session_id}/complete", headers=HEADERS)
        assert busy.status_code == 429
        assert busy.json()["detail"]["code"] == "upload_check_busy"
        assert busy.headers["retry-after"] == "5"
        with cloud_engine.connect() as conn:
            status = conn.execute(
                sa.select(upload_sessions.c.status).where(upload_sessions.c.id == session_id)
            ).scalar_one()
            kept = conn.execute(sa.select(sa.func.count()).select_from(assets_table)).scalar()
        # not rejected, and not kept either: nothing is accepted without its check
        assert (status, kept) == ("completed", 0)

        again = client.post(f"/api/uploads/{session_id}/complete", headers=HEADERS)

    assert again.status_code == 200, again.text
    assert again.json()["status"] == "accepted"
