"""An upload's storage hold lasts as long as its session, and a hold that lapsed anyway (a song
checked days after it was sent) is taken again before the song is kept, or the song is refused as
"no room". A lapsed hold is never committed: that used to refuse the song with the reservation's id
in the words (`ReservationClosed`)."""

from __future__ import annotations

import pytest
import sqlalchemy as sa
from support.cloud_storage_fakes import FakeS3, Limits
from support.cloud_usage_quota import FREE, commit, reserve, run, set_plan, usage

from selecta.billing.plans import GB
from selecta.persistence import transaction
from selecta.storage.api import _QuotaAdapter
from selecta.storage.parts import PART_SIZE
from selecta.storage.uploads import FileSpec, Probe, Status, Uploads
from selecta.usage import quota
from selecta.usage.quota import QuotaExceeded, ReservationState
from selecta.usage.schema import storage_reservations

UPLOADS_WS = "ws-holds"
SIZE = PART_SIZE + 10


def held_until(engine, reservation_id: str) -> tuple[str, float]:
    with transaction(engine) as conn:
        row = conn.execute(
            sa.select(storage_reservations.c.state, storage_reservations.c.expires_at)
            .where(storage_reservations.c.id == reservation_id)
        ).one()
    return row.state, float(row.expires_at)


# -- the quota package -------------------------------------------------------------------------


def test_renew_keeps_an_active_hold_longer_and_never_shortens_or_reopens_one(cloud_engine, clock):
    held = reserve(cloud_engine, 1 * GB, ttl=100)
    run(cloud_engine, quota.renew, held.id, held.expires_at + 1_000)
    assert held_until(cloud_engine, held.id) == ("active", held.expires_at + 1_000)
    run(cloud_engine, quota.renew, held.id, held.expires_at)
    assert held_until(cloud_engine, held.id)[1] == held.expires_at + 1_000
    commit(cloud_engine, held)
    run(cloud_engine, quota.renew, held.id, held.expires_at + 5_000)
    assert held_until(cloud_engine, held.id) == ("committed", held.expires_at + 1_000)


def test_a_lapsed_hold_is_taken_again_when_the_bytes_still_fit(cloud_engine, clock):
    set_plan(cloud_engine, FREE)
    held = reserve(cloud_engine, 1 * GB, ttl=1e-6)
    clock.advance(1)
    assert quota.expire_reservations(cloud_engine) == 1
    assert usage(cloud_engine).reserved_bytes == 0
    back = run(cloud_engine, quota.revive, held.id)
    assert back.state is ReservationState.ACTIVE
    assert usage(cloud_engine).reserved_bytes == 1 * GB
    assert commit(cloud_engine, held).state is ReservationState.COMMITTED
    found = usage(cloud_engine)
    assert (found.reserved_bytes, found.committed_bytes) == (0, 1 * GB)


def test_an_active_hold_is_returned_as_it_is_and_never_counted_twice(cloud_engine, clock):
    set_plan(cloud_engine, FREE)
    held = reserve(cloud_engine, 1 * GB)
    assert run(cloud_engine, quota.revive, held.id).state is ReservationState.ACTIVE
    assert usage(cloud_engine).reserved_bytes == 1 * GB


def test_a_lapsed_hold_that_no_longer_fits_is_refused_and_counts_nothing(cloud_engine, clock):
    set_plan(cloud_engine, FREE, limit_bytes=2 * GB)
    held = reserve(cloud_engine, 1 * GB, ttl=1e-6)
    clock.advance(1)
    quota.expire_reservations(cloud_engine)
    commit(cloud_engine, reserve(cloud_engine, int(1.5 * GB), "other-song"))
    with pytest.raises(QuotaExceeded):
        run(cloud_engine, quota.revive, held.id)
    found = usage(cloud_engine)
    assert (found.reserved_bytes, found.committed_bytes) == (0, int(1.5 * GB))
    assert held_until(cloud_engine, held.id)[0] == "expired"


# -- an upload kept after its hold lapsed -----------------------------------------------------


def sent_and_completed(engine, fake: FakeS3, uploads: Uploads):
    with transaction(engine, UPLOADS_WS) as conn:
        planned = uploads.plan_batch(conn, UPLOADS_WS, [FileSpec("song.wav", SIZE)])[0]
    session = planned.session
    assert session is not None
    fake.upload_sizes(session.upload_id, [PART_SIZE, 10])
    with transaction(engine, UPLOADS_WS) as conn:
        done = uploads.complete(conn, session.id, workspace_id=UPLOADS_WS)
    assert done.status is Status.COMPLETED
    return done.session


def lapse(engine, reservation_id: str) -> None:
    """Let the hold run out the way the maintenance leader ends it."""
    with transaction(engine) as conn:
        conn.execute(
            sa.update(storage_reservations)
            .where(storage_reservations.c.id == reservation_id)
            .values(expires_at=0)
        )
    assert quota.expire_reservations(engine) == 1


def accept(engine, uploads: Uploads, session_id: str):
    with transaction(engine, UPLOADS_WS) as conn:
        return uploads.accept(
            conn, session_id, Probe("wav", 60.0, 44_100, 2, "d" * 64, SIZE),
            workspace_id=UPLOADS_WS,
        )


def test_completing_an_upload_keeps_its_hold_as_long_as_the_session(cloud_engine):
    uploads = Uploads(FakeS3(), quota=_QuotaAdapter(), limits=Limits())
    fake = uploads.client
    session = sent_and_completed(cloud_engine, fake, uploads)
    state, until = held_until(cloud_engine, session.reservation_id)
    assert state == "active"
    assert until >= session.expires_at


def test_an_upload_checked_after_its_hold_lapsed_is_kept_and_counted(cloud_engine):
    fake = FakeS3()
    uploads = Uploads(fake, quota=_QuotaAdapter(), limits=Limits())
    session = sent_and_completed(cloud_engine, fake, uploads)
    lapse(cloud_engine, session.reservation_id)
    outcome = accept(cloud_engine, uploads, session.id)
    assert outcome.status is Status.ACCEPTED
    with transaction(cloud_engine, UPLOADS_WS) as conn:
        found = quota.usage(conn, UPLOADS_WS)
    assert (found.reserved_bytes, found.committed_bytes) == (0, SIZE)


def test_an_upload_whose_lapsed_hold_no_longer_fits_is_refused_as_no_room(cloud_engine):
    fake = FakeS3()
    uploads = Uploads(fake, quota=_QuotaAdapter(), limits=Limits())
    session = sent_and_completed(cloud_engine, fake, uploads)
    lapse(cloud_engine, session.reservation_id)
    with transaction(cloud_engine, UPLOADS_WS) as conn:
        quota.set_limit(conn, UPLOADS_WS, FREE, limit_bytes=SIZE - 1)
    outcome = accept(cloud_engine, uploads, session.id)
    assert outcome.status is Status.REJECTED
    assert outcome.session.refusal_code == "quota"
    assert "reservation" not in (outcome.error or "").lower()
    assert fake.count("copy_object") == 0
    with transaction(cloud_engine, UPLOADS_WS) as conn:
        found = quota.usage(conn, UPLOADS_WS)
    assert (found.reserved_bytes, found.committed_bytes) == (0, 0)
