"""Songs uploaded before their tags were read are named from them, and the hosted card hears
what the catalogue calls each song.

Found on staging, 2026-11-29 (T-20261129-9f92): uploads made before the tag fix were called
"013 Victony FRE$H" by "Unknown artist", with no album or genre, and only uploading a file again
named it. `storage.name_from_tags` reads each such stored file's tags once, in the upload
sandbox, and names its song while the artist is still unknown. `GET /api/hosted/songs` sent only
each upload's file name (T-20261125-b9c3); it now sends the catalogue's title and artist too.

The sandbox tests need the child to import this checkout's `selecta`, as every upload sandbox
test does.
"""

from __future__ import annotations

import hashlib
from types import SimpleNamespace

import pytest
import sqlalchemy as sa
from test_cloud_runner_audio import Context, job
from test_hosted_stuck_jobs import finish, hosted  # noqa: F401 - the shared hosted fixture
from upload_hostile_files import flac

from selecta import flags, hosted_render, maintain_hosted
from selecta.engine_store import EngineStore
from selecta.engine_store import songs as engine_songs
from selecta.engine_store.schema import analysis
from selecta.gateway_cloud import register_upload_checks
from selecta.local_media import store as local_media_store
from selecta.local_media.hashes_schema import local_song_hashes
from selecta.local_media.schema import local_songs
from selecta.persistence import db_now, new_id, transaction
from selecta.scheduling.policy import WorkerCaps
from selecta.storage import catalogue_link, name_from_tags
from selecta.storage.keys import original_key
from selecta.storage.sandbox import Busy
from selecta.storage.schema import assets, upload_sessions
from selecta.work import catalogue
from selecta.work.errors import ResultRejected
from selecta.work.schema import jobs
from selecta.workers import audio_handlers, cloud
from selecta.workers.context import InputInvalid, TransientError

TAGS = {"title": "FRE$H", "artist": "VICTONY", "album": "AFROBEATS HITS", "genre": "AFROBEATS",
        "year": "2026"}


def stored(engine, ws: str, body: bytes, file_name: str, *, tags=None,
           song: bool = True) -> SimpleNamespace:
    """An accepted upload as one was kept before 2026-11-29 (`tags` None): its stored file, its
    upload's file name and its catalogue song, named from that file name."""
    asset_id, sha = new_id(), hashlib.sha256(body).hexdigest()
    with transaction(engine, ws) as conn:
        now = db_now(conn)
        conn.execute(upload_sessions.insert().values(
            id=asset_id, workspace_id=ws, display_name=file_name, declared_size=len(body),
            content_type="audio/flac", sha256=sha, part_size=8 * 1024 * 1024,
            staging_key=f"s/{asset_id}", status="accepted", created_at=now, updated_at=now,
            expires_at=now))
        conn.execute(assets.insert().values(
            id=asset_id, workspace_id=ws, original_key=original_key(ws, asset_id),
            size=len(body), sha256=sha, format="flac", duration_s=180.0, sample_rate=44_100,
            channels=2, created_at=now))
        song_id = catalogue_link.register_upload(
            conn, ws, sha256=sha, file_name=file_name, duration_s=180.0, codec="flac",
            sample_rate=44_100, tags=tags) if song else None
    return SimpleNamespace(asset_id=asset_id, sha=sha, song_id=song_id,
                           key=original_key(ws, asset_id))


@pytest.fixture
def world(hosted):  # noqa: F811 - the shared hosted fixture: an engine, its work and a workspace
    return hosted


def asked(engine, ws: str) -> list:
    with transaction(engine) as conn:
        return conn.execute(sa.select(jobs.c.id, jobs.c.state, jobs.c.input_ref).where(
            jobs.c.workspace_id == ws, jobs.c.type == name_from_tags.JOB_TYPE)).all()


def song_row(engine, ws: str, song_id: int):
    with transaction(engine, ws) as conn:
        return conn.execute(sa.select(local_songs).where(
            local_songs.c.workspace_id == ws, local_songs.c.id == song_id)).one()


def tagged_flac(path):
    from mutagen.flac import FLAC

    flac(path)
    tagged = FLAC(path)
    tagged["title"], tagged["artist"], tagged["album"] = (
        TAGS["title"], TAGS["artist"], TAGS["album"])
    tagged["genre"], tagged["date"] = TAGS["genre"], TAGS["year"]
    tagged.save()
    return path


def apply(engine, ws: str, ref, result) -> None:
    """The gateway's applier, inside a job's transaction: the naming runs once it commits."""
    with transaction(engine) as conn:
        name_from_tags.applier(engine)(conn, SimpleNamespace(workspace_id=ws, input_ref=ref),
                                       result, None)


# --- which songs are asked about ----------------------------------------------------------


def test_each_song_named_from_its_file_name_is_asked_about_once(world):
    engine, work, ws = world
    old = stored(engine, ws, b"old", "013 Victony FRE$H.flac")
    again = stored(engine, ws, b"old", "013 Victony FRE$H (1).flac")  # the same file twice
    stored(engine, ws, b"tagged", "track01.flac", tags={"title": "Essence", "artist": "Wizkid"})
    stored(engine, ws, b"split", "Rema - Calm Down.flac")  # its file name named the artist
    gone = stored(engine, ws, b"gone", "gone.flac")
    with transaction(engine, ws) as conn:
        conn.execute(assets.update().where(assets.c.id == gone.asset_id)
                     .values(deleted_at=db_now(conn)))
        # a song only a device has: there is no stored file to read
        local_media_store.register_songs(conn, ws, [
            {"content_sha256": "d" * 64, "title": "Device", "artist": "Unknown artist"}])
    assert again.song_id == old.song_id
    assert name_from_tags.ask(engine, work.store) == 1
    (first,) = asked(engine, ws)
    assert first.input_ref["objects"][0] in {old.key, again.key}
    assert {k: v for k, v in first.input_ref.items() if k != "objects"} == {
        "source_sha256": old.sha, "song_id": old.song_id}
    assert name_from_tags.ask(engine, work.store) == 0  # its job is still waiting
    finish(engine, first.id, "succeeded")
    assert name_from_tags.ask(engine, work.store) == 0  # read once, whatever it found
    finish(engine, first.id, "failed", "engine_bug")
    assert name_from_tags.ask(engine, work.store) == 0
    assert len(asked(engine, ws)) == 1


def test_an_upload_kept_under_another_hash_of_its_song_is_asked_about_too(world):
    engine, work, ws = world
    upload = stored(engine, ws, b"new bytes", "Night Drive.flac", song=False)
    with transaction(engine, ws) as conn:
        (song,) = local_media_store.register_songs(conn, ws, [
            {"content_sha256": "e" * 64, "title": "Night Drive", "artist": "Unknown artist"}])
        conn.execute(local_song_hashes.insert().values(
            workspace_id=ws, content_sha256=upload.sha, song_id=song["song_id"],
            created_at=db_now(conn)))
    assert name_from_tags.ask(engine, work.store, limit=5) == 1
    (row,) = asked(engine, ws)
    assert row.input_ref == {"objects": [upload.key], "source_sha256": upload.sha,
                             "song_id": song["song_id"]}


def test_the_maintenance_leader_asks_only_while_the_flag_is_on(world):
    engine, _work, ws = world
    stored(engine, ws, b"old", "old.flac")
    plan = SimpleNamespace(tasks=[], disabled={})
    maintain_hosted.add_tasks(engine, {}, plan)
    assert "set SELECTA_R2_ACCOUNT_ID" in plan.disabled["name_from_tags"]
    plan = SimpleNamespace(tasks=[], disabled={})
    maintain_hosted.add_tasks(engine, dict.fromkeys(maintain_hosted.R2_ENV, "x"), plan)
    (task,) = [task for task in plan.tasks if task.name == "name_from_tags"]
    assert task.every_s == name_from_tags.EVERY_S == 600.0
    flags.use("-storage.name_from_tags")
    assert task.run(None) == 0 and asked(engine, ws) == []
    flags.use(None)
    assert task.run(None) == 1


# --- naming a song from what its file says -----------------------------------------------


def test_a_file_s_tags_name_its_song_and_the_genre_reaches_the_engine_store(world, tmp_path):
    """The whole way: asked, claimed by a cpu-light worker, read in the sandbox, applied."""
    engine, work, ws = world
    path = tagged_flac(tmp_path / "013 Victony FRE$H.flac")
    upload = stored(engine, ws, path.read_bytes(), "013 Victony FRE$H.flac")
    register_upload_checks(engine, work.store)
    assert name_from_tags.ask(engine, work.store) == 1
    claimed = work.store.claim("cpu-light", WorkerCaps(
        pool="cpu-light", worker_id="w-1", job_types=frozenset({"song.tags"})))
    assert claimed is not None and claimed.job.type == "song.tags"
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    result = audio_handlers.handlers()["song.tags"](claimed.job, Context(scratch, path))
    assert result == {"tags": TAGS}
    work.store.complete(claimed.attempt_id, claimed.fencing_token, result=result)
    named = song_row(engine, ws, upload.song_id)
    assert (named.title, named.artist, named.album, named.genre, named.release_year) == (
        "FRE$H", "VICTONY", "AFROBEATS HITS", "AFROBEATS", 2026)
    # the mix ideas choose songs by genre family from the engine store's row for the song
    with transaction(engine, ws) as conn:
        conn.execute(analysis.insert().values(song_id=upload.song_id, workspace_id=ws, version=1))
    store = EngineStore(engine, ws)
    with store.read() as conn:
        assert engine_songs._facts(store, conn, upload.song_id)["genre"] == "AFROBEATS"
    assert name_from_tags.ask(engine, work.store) == 0


def test_a_name_the_member_gave_is_never_touched(world):
    engine, work, ws = world
    upload = stored(engine, ws, b"old", "013 Victony FRE$H.flac")
    name_from_tags.ask(engine, work.store)
    (row,) = asked(engine, ws)
    with transaction(engine, ws) as conn:  # renamed while the job waited
        conn.execute(local_songs.update().where(local_songs.c.id == upload.song_id)
                     .values(title="Fresh", artist="Victony"))
    apply(engine, ws, row.input_ref, {"tags": TAGS})
    kept = song_row(engine, ws, upload.song_id)
    assert (kept.title, kept.artist, kept.genre) == ("Fresh", "Victony", None)


def test_tags_without_an_artist_leave_the_name_the_file_gave(world):
    engine, work, ws = world
    upload = stored(engine, ws, b"old", "013 Victony FRE$H.flac")
    ref = {"objects": [upload.key], "source_sha256": upload.sha, "song_id": upload.song_id}
    for result in ({"tags": {"title": "FRE$H", "genre": "AFROBEATS"}}, {"tags": {}}, {}):
        apply(engine, ws, ref, result)
    kept = song_row(engine, ws, upload.song_id)
    assert (kept.title, kept.artist, kept.genre) == (
        "013 Victony FRE$H", catalogue_link.UNKNOWN_ARTIST, None)
    # an artist tag with no title keeps the title the file name gave
    apply(engine, ws, ref, {"tags": {"artist": "VICTONY"}})
    named = song_row(engine, ws, upload.song_id)
    assert (named.title, named.artist) == ("013 Victony FRE$H", "VICTONY")


def test_a_garbled_answer_fails_the_job(world):
    engine, _work, ws = world
    upload = stored(engine, ws, b"old", "old.flac")
    ref = {"objects": [upload.key], "source_sha256": upload.sha, "song_id": upload.song_id}
    for result in ({"tags": "VICTONY"}, ["tags"], "tags"):
        with pytest.raises(ResultRejected):
            apply(engine, ws, ref, result)
    for broken in ({**ref, "song_id": "7"}, {**ref, "song_id": True}, {"song_id": 7}, None):
        with pytest.raises(ResultRejected):
            apply(engine, ws, broken, {"tags": TAGS})
    assert song_row(engine, ws, upload.song_id).artist == catalogue_link.UNKNOWN_ARTIST


# --- the worker's half --------------------------------------------------------------------


def test_a_cpu_light_worker_reads_tags_for_the_name_flag():
    kind = catalogue.lookup("song.tags")
    assert (kind.pool, kind.flag_id) == ("cpu-light", "storage.name_from_tags")
    assert "song.tags" in cloud.handlers_for("cpu-light", "ffmpeg")
    assert "song.tags" not in cloud.handlers_for("cpu-heavy", "ffmpeg")
    assert flags.registry()["storage.name_from_tags"].default is True


def test_a_stored_file_s_tags_are_read_in_the_upload_sandbox(tmp_path, monkeypatch):
    path = tagged_flac(tmp_path / "song.flac")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    read = audio_handlers.handlers()["song.tags"]
    ctx = Context(scratch, path)
    assert read(job({"source_sha256": digest, "song_id": 7}), ctx) == {"tags": TAGS}
    assert ctx.progressed == [(1, 1)]
    # a file the sandbox refuses has no names to give, and a bare one has none
    junk = tmp_path / "junk.flac"
    junk.write_bytes(b"not audio at all " * 64)
    junk_sha = hashlib.sha256(junk.read_bytes()).hexdigest()
    assert read(job({"source_sha256": junk_sha, "song_id": 7}), Context(scratch, junk)) == {
        "tags": {}}
    bare = flac(tmp_path / "bare.flac")
    bare_sha = hashlib.sha256(bare.read_bytes()).hexdigest()
    assert read(job({"source_sha256": bare_sha, "song_id": 7}), Context(scratch, bare)) == {
        "tags": {}}
    with pytest.raises(InputInvalid):
        read(job({"source_sha256": digest}), ctx)

    def busy(_path):
        raise Busy()

    monkeypatch.setattr("selecta.storage.sandbox.tags_in_sandbox", busy)
    with pytest.raises(TransientError):
        read(job({"source_sha256": digest, "song_id": 7}), ctx)

    def broken(_path):
        raise OSError("no sandbox here")

    # a sandbox that cannot start fails the job, so the file is not taken as read
    monkeypatch.setattr("selecta.storage.sandbox.tags_in_sandbox", broken)
    with pytest.raises(OSError):
        read(job({"source_sha256": digest, "song_id": 7}), ctx)


# --- the hosted card (T-20261125-b9c3) -----------------------------------------------------


def test_the_hosted_card_hears_what_the_catalogue_calls_each_song(world):
    engine, _work, ws = world
    tagged = stored(engine, ws, b"tagged", "track01.flac",
                    tags={"title": "Essence", "artist": "Wizkid"})
    unknown = stored(engine, ws, b"unknown", "013 Victony FRE$H.flac")
    loose = stored(engine, ws, b"loose", "Loose.flac", song=False)
    other = stored(engine, ws, b"other bytes", "Night Drive (edit).flac", song=False)
    removed = stored(engine, ws, b"removed", "Rex - Gone.flac")
    with transaction(engine, ws) as conn:
        (song,) = local_media_store.register_songs(conn, ws, [
            {"content_sha256": "f" * 64, "title": "Night Drive", "artist": "Rex"}])
        conn.execute(local_song_hashes.insert().values(
            workspace_id=ws, content_sha256=other.sha, song_id=song["song_id"],
            created_at=db_now(conn)))
        conn.execute(local_songs.update().where(local_songs.c.id == removed.song_id)
                     .values(deleted_at=db_now(conn)))
    by_id = {entry["asset_id"]: entry for entry in hosted_render.songs_status(engine, ws)["songs"]}
    words = {key: (entry["name"], entry["title"], entry["artist"])
             for key, entry in by_id.items()}
    assert words == {
        tagged.asset_id: ("track01.flac", "Essence", "Wizkid"),
        unknown.asset_id: ("013 Victony FRE$H.flac", "013 Victony FRE$H", None),
        loose.asset_id: ("Loose.flac", None, None),
        other.asset_id: ("Night Drive (edit).flac", "Night Drive", "Rex"),
        removed.asset_id: ("Rex - Gone.flac", None, None),
    }
