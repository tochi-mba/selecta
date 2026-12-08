"""Upload plans and sessions on the server, made cheaper and kinder on 2026-12-06.

- A plan takes the quota lock once, asks about duplicates once and writes its sessions together,
  so its statements do not grow with its files (eleven a file before); completion hands the
  sandbox the hash the download measured instead of reading the file again (T-20261130-a76c).
- A song longer than the plan takes is refused with the stable code `plan_duration`
  (T-20261130-cf49).
- Asking for parts keeps a session and its storage hold alive, never past what the staging
  bucket keeps of an unfinished upload (T-20261130-df71).
- Keeping one upload of some bytes ends the workspace's other uploads of them that are still
  taking parts, so Unfinished uploads stops listing songs already in the library
  (T-20261126-138b).
"""

from __future__ import annotations

import hashlib

import pytest
import sqlalchemy as sa
from sqlalchemy import event
from support.cloud_storage_fakes import FakeS3, Limits
from support.cloud_upload_api import (
    HEADERS,
    ClosingS3,
    _cloud_app,
    _plan,
    _send,
    fixture_the_api_checks_uploads,  # noqa: F401
)
from support.cloud_usage_quota import FREE
from upload_hostile_files import wav

from selecta.billing.plans import plan_for
from selecta.persistence import db_now, transaction
from selecta.storage import sandbox
from selecta.storage.api import _DuplicateAdapter, _QuotaAdapter
from selecta.storage.schema import upload_sessions
from selecta.storage.uploads import (
    ALREADY_STORED,
    KEEP_ALIVE_STEP,
    PLAN_DURATION,
    SESSION_TTL,
    UNFINISHED_LIFETIME,
    UNFINISHED_MARGIN,
    FileSpec,
    Probe,
    Status,
    Uploads,
    UploadSession,
)
from selecta.usage import quota
from selecta.usage.schema import storage_reservations

WS = "ws-plan"
OTHER = "ws-plan-other"
SIZE = 1_000
DAY = 86_400


def _uploads(fake: FakeS3 | None = None) -> Uploads:
    return Uploads(fake or FakeS3(), quota=_QuotaAdapter(), limits=Limits(),
                   duplicates=_DuplicateAdapter(), max_workers=1)


def _files(count: int, label: str) -> list[FileSpec]:
    return [FileSpec(f"{label}-{n}.flac", SIZE,
                     sha256=hashlib.sha256(f"{label}-{n}".encode()).hexdigest())
            for n in range(count)]


def _plan_counting(engine, uploads: Uploads, files: list[FileSpec]) -> int:
    seen: list[str] = []

    def count(_conn, _cursor, statement, *_rest):
        seen.append(statement)

    event.listen(engine, "before_cursor_execute", count)
    try:
        with transaction(engine, WS) as conn:
            results = uploads.plan_batch(conn, WS, files)
    finally:
        event.remove(engine, "before_cursor_execute", count)
    assert all(result.session for result in results), [result.refused for result in results]
    return len(seen)


def _uploading(engine, uploads: Uploads, name: str = "song.flac", sha: str | None = None,
               workspace: str = WS) -> UploadSession:
    with transaction(engine, workspace) as conn:
        (planned,) = uploads.plan_batch(conn, workspace, [FileSpec(name, SIZE, sha256=sha)])
    assert planned.session is not None and planned.session.status is Status.UPLOADING
    return planned.session


def _age(engine, session_id: str, *, started_ago: float, expires_in: float,
         workspace: str = WS) -> None:
    """Make a session look as if it began `started_ago` seconds back and ends in `expires_in`."""
    with transaction(engine, workspace) as conn:
        now = db_now(conn)
        conn.execute(sa.update(upload_sessions).where(upload_sessions.c.id == session_id)
                     .values(created_at=now - started_ago, expires_at=now + expires_in))


def _held_until(engine, reservation_id: str) -> tuple[str, float]:
    with transaction(engine) as conn:
        row = conn.execute(
            sa.select(storage_reservations.c.state, storage_reservations.c.expires_at)
            .where(storage_reservations.c.id == reservation_id)
        ).one()
    return row.state, float(row.expires_at)


# -- one plan, a few statements (a76c) ---------------------------------------------------------


def test_a_plan_reads_and_writes_as_often_for_200_files_as_for_5(cloud_engine):
    uploads = _uploads()
    _plan_counting(cloud_engine, uploads, _files(1, "first"))  # the quota row exists after this
    few = _plan_counting(cloud_engine, uploads, _files(5, "few"))
    many = _plan_counting(cloud_engine, uploads, _files(200, "many"))
    # 2026-11-30: 55 statements for 5 files and about 14 a file with hashes
    assert many == few
    assert few <= 20


def test_one_lock_holds_a_plan_in_order_and_refuses_only_what_no_longer_fits(cloud_engine):
    with transaction(cloud_engine, WS) as conn:
        quota.set_limit(conn, WS, FREE, limit_bytes=1_000)
        first, second, third, again = quota.reserve_many(
            conn, WS, [("a", 600), ("b", 500), ("c", 400), ("a", 600)])
    assert isinstance(second, quota.QuotaExceeded) and second.requested == 500
    assert (first.bytes, third.bytes) == (600, 400)
    assert again == first  # a session asked for twice holds its bytes once
    with transaction(cloud_engine, WS) as conn:
        assert quota.usage(conn, WS).reserved_bytes == 1_000
        assert quota.reserve_many(conn, WS, []) == []


def test_a_plan_past_the_room_left_refuses_those_files_as_no_room(cloud_engine):
    with transaction(cloud_engine, WS) as conn:
        quota.set_limit(conn, WS, FREE, limit_bytes=2 * SIZE)
    uploads = _uploads()
    with transaction(cloud_engine, WS) as conn:
        results = uploads.plan_batch(conn, WS, _files(3, "room"))
    assert [bool(result.session) for result in results] == [True, True, False]
    assert results[2].refusal_code == "quota"
    with transaction(cloud_engine, WS) as conn:
        kept = conn.execute(sa.select(sa.func.count()).select_from(upload_sessions)
                            .where(upload_sessions.c.workspace_id == WS)).scalar_one()
    assert kept == 2  # a refused file leaves no session behind


def test_a_plan_still_names_the_same_bytes_sent_twice(cloud_engine):
    uploads = _uploads()
    sha = hashlib.sha256(b"twice").hexdigest()
    with transaction(cloud_engine, WS) as conn:
        first, second = uploads.plan_batch(
            conn, WS, [FileSpec("a.flac", SIZE, sha256=sha), FileSpec("b.flac", SIZE, sha256=sha)])
    assert first.same_as is None and second.same_as == first.session.id
    with transaction(cloud_engine, WS) as conn:
        (later,) = uploads.plan_batch(conn, WS, [FileSpec("c.flac", SIZE, sha256=sha)])
    # either live upload of those bytes can carry on
    assert later.same_as in {first.session.id, second.session.id}


def test_the_sandbox_takes_the_hash_the_download_measured(tmp_path, monkeypatch):
    path = wav(tmp_path / "song.wav")
    monkeypatch.setattr(sandbox, "file_sha256", lambda _path: pytest.fail("hashed it again"))
    found = sandbox.probe_in_sandbox(path, known=(path.stat().st_size, "a" * 64))
    assert (found.sha256, found.size) == ("a" * 64, path.stat().st_size)


def test_completion_hands_the_probe_the_size_and_hash_of_the_download(cloud_engine):
    seen: list = []

    def probe(_path, known=None):
        seen.append(known)
        return Probe("mp3", 90.0, 44_100, 2, known[1], known[0])

    data = b"y" * 10
    objects = ClosingS3()
    with _cloud_app(cloud_engine, objects, probe=probe) as client:
        (planned,) = _plan(client, {"name": "a.mp3", "size": len(data)})
        _send(objects, data)
        body = client.post(f"/api/uploads/{planned['session']['id']}/complete",
                           headers=HEADERS).json()
    assert body["status"] == "accepted"
    assert seen == [(len(data), hashlib.sha256(data).hexdigest())]


# -- longer than the plan takes (cf49) ---------------------------------------------------------


def test_a_song_longer_than_the_plan_takes_answers_with_its_own_code(cloud_engine):
    longest = plan_for("free").max_upload_seconds
    data = b"z" * 10
    objects = ClosingS3()

    def probe(_path, known=None):
        return Probe("mp3", longest + 60.0, 44_100, 2, known[1], known[0])

    with _cloud_app(cloud_engine, objects, probe=probe) as client:
        (planned,) = _plan(client, {"name": "long.mp3", "size": len(data)})
        _send(objects, data)
        body = client.post(f"/api/uploads/{planned['session']['id']}/complete",
                           headers=HEADERS).json()
    assert body["status"] == "rejected"
    assert body["rejection_code"] == PLAN_DURATION
    assert "over your plan's" in body["error"]


# -- a paused upload carries on (df71) ---------------------------------------------------------


def test_asking_for_parts_keeps_a_paused_upload_and_its_hold_alive(cloud_engine):
    uploads = _uploads()
    session = _uploading(cloud_engine, uploads)
    _age(cloud_engine, session.id, started_ago=DAY + 600, expires_in=DAY - 600)
    with transaction(cloud_engine, WS) as conn:
        kept = uploads.keep_alive(conn, uploads.get(conn, session.id))
        now = db_now(conn)
    assert kept.expires_at == pytest.approx(now + SESSION_TTL, abs=5)
    state, until = _held_until(cloud_engine, session.reservation_id)
    assert state == "active" and until >= kept.expires_at


def test_a_session_is_never_kept_past_what_staging_keeps_of_its_parts(cloud_engine):
    uploads = _uploads()
    session = _uploading(cloud_engine, uploads)
    _age(cloud_engine, session.id, started_ago=UNFINISHED_LIFETIME - DAY, expires_in=60)
    with transaction(cloud_engine, WS) as conn:
        kept = uploads.keep_alive(conn, uploads.get(conn, session.id))
    assert kept.expires_at == pytest.approx(
        kept.created_at + UNFINISHED_LIFETIME - UNFINISHED_MARGIN, abs=1)


def test_a_fresh_session_is_not_written_and_an_ended_one_is_not_brought_back(cloud_engine):
    uploads = _uploads()
    session = _uploading(cloud_engine, uploads)
    with transaction(cloud_engine, WS) as conn:
        same = uploads.keep_alive(conn, uploads.get(conn, session.id))
    assert same.expires_at == session.expires_at  # less than KEEP_ALIVE_STEP to gain
    assert KEEP_ALIVE_STEP >= 60
    _age(cloud_engine, session.id, started_ago=3 * DAY, expires_in=-60)
    with transaction(cloud_engine, WS) as conn:
        ended = uploads.keep_alive(conn, uploads.get(conn, session.id))
        assert ended.expires_at < db_now(conn)


def test_the_parts_route_moves_an_upload_on(cloud_engine):
    objects = ClosingS3()
    with _cloud_app(cloud_engine, objects) as client:
        (planned,) = _plan(client, {"name": "a.mp3", "size": 10})
        session_id = planned["session"]["id"]
        _age(cloud_engine, session_id, started_ago=DAY, expires_in=DAY, workspace="workspace-a")
        before = client.get(f"/api/uploads/{session_id}", headers=HEADERS).json()["upload"]
        asked = client.post(f"/api/uploads/{session_id}/parts", headers=HEADERS,
                            json={"part_numbers": [1]})
        assert asked.status_code == 200, asked.text
        after = client.get(f"/api/uploads/{session_id}", headers=HEADERS).json()["upload"]
    assert after["expires_at"] >= before["expires_at"] + DAY - 60


# -- superseded uploads end (138b) -------------------------------------------------------------


def test_keeping_one_upload_of_some_bytes_ends_the_others_still_taking_parts(cloud_engine):
    fake = FakeS3()
    uploads = _uploads(fake)
    sha = hashlib.sha256(b"song").hexdigest()
    first = _uploading(cloud_engine, uploads, "a.flac", sha)
    # the page lets go of a second plan of the same bytes; this one's letting go was lost
    second = _uploading(cloud_engine, uploads, "copy of a.flac", sha)
    elsewhere = _uploading(cloud_engine, uploads, "a.flac", sha, workspace=OTHER)
    fake.upload_sizes(first.upload_id, [SIZE])
    with transaction(cloud_engine, WS) as conn:
        assert uploads.complete(conn, first.id, workspace_id=WS).status is Status.COMPLETED
    with transaction(cloud_engine, WS) as conn:
        kept = uploads.accept(conn, first.id, Probe("flac", 60.0, 44_100, 2, sha, SIZE),
                              workspace_id=WS)
    assert kept.status is Status.ACCEPTED
    with transaction(cloud_engine, WS) as conn:
        ended = uploads.get(conn, second.id)
        assert quota.usage(conn, WS).reserved_bytes == 0
    assert (ended.status, ended.error) == (Status.ABORTED, ALREADY_STORED)
    assert _held_until(cloud_engine, second.reservation_id)[0] == "released"
    with transaction(cloud_engine, OTHER) as conn:
        assert uploads.get(conn, elsewhere.id).status is Status.UPLOADING
    # and the bytes, once stored, are what a later plan of them names, asked once for the plan
    with transaction(cloud_engine, WS) as conn:
        (again,) = uploads.plan_batch(conn, WS, [FileSpec("a.flac", SIZE, sha256=sha)])
    assert again.duplicate_of == first.id
