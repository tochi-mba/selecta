"""Staging walkthrough fixes (docs/engineering/staging-walkthrough-notes.md): an accepted upload
joins the catalogue, and a storage failure says so plainly and alerts an operator once."""

from __future__ import annotations

import sqlalchemy as sa
from support.cloud_upload_api import HEADERS, ClosingS3, _cloud_app, _plan, _send

from selecta import flags
from selecta.admin.schema import platform_alerts
from selecta.local_media import store
from selecta.local_media.schema import local_songs
from selecta.persistence import transaction
from selecta.storage import failures
from selecta.storage.catalogue_link import UNKNOWN_ARTIST, register_upload, title_and_artist
from selecta.storage.objects import R2Error


def test_an_artist_and_title_file_name_is_split():
    assert title_and_artist("Adekunle Gold - Call on Me.mp3") == ("Call on Me", "Adekunle Gold")
    assert title_and_artist("Untitled jam.flac") == ("Untitled jam", UNKNOWN_ARTIST)
    assert title_and_artist(" - .wav") == ("-", UNKNOWN_ARTIST)


def test_an_accepted_upload_appears_in_the_catalogue(cloud_engine):
    flags.use("-storage.upload_check_worker")  # the API's own check: no worker here
    objects = ClosingS3()
    with _cloud_app(cloud_engine, objects) as client:
        (planned,) = _plan(client, {"name": "Adekunle Gold - Call on Me.mp3", "size": 10})
        _send(objects, b"x" * 10)
        body = client.post(
            f"/api/uploads/{planned['session']['id']}/complete", headers=HEADERS
        ).json()
    assert body["status"] == "accepted"
    with transaction(cloud_engine, "workspace-a") as conn:
        songs, _ = store.list_songs(conn, "workspace-a", after=0, limit=10)
    assert [(song["title"], song["artist"]) for song in songs] == [("Call on Me", "Adekunle Gold")]


def test_a_song_already_imported_keeps_its_own_tags(cloud_engine):
    with transaction(cloud_engine, "ws") as conn:
        store.register_songs(conn, "ws", [{"content_sha256": "a" * 64, "title": "Real Title",
                                           "artist": "Real Artist"}])
        found = register_upload(conn, "ws", sha256="A" * 64, file_name="wrong - name.mp3",
                                duration_s=1.0, codec="mp3", sample_rate=44_100)
        rows = conn.execute(sa.select(local_songs.c.id, local_songs.c.title)).all()
    assert len(rows) == 1 and rows[0].title == "Real Title" and found == rows[0].id


def test_a_storage_failure_says_so_with_a_reference_and_alerts_once(cloud_engine):
    missing = R2Error("gone", status=404, code="NoSuchBucket")
    first = failures.storage_failure(cloud_engine, missing)
    second = failures.storage_failure(cloud_engine, missing)
    assert first.status_code == 503
    assert first.detail["code"] == "storage_unavailable"
    assert "Nothing was lost" in first.detail["message"]
    assert first.detail["reference"] in first.detail["message"]
    assert "updated" not in first.detail["message"]
    assert second.detail["reference"] != first.detail["reference"]
    with cloud_engine.connect() as conn:
        alerts = conn.execute(
            sa.select(platform_alerts.c.summary)
            .where(platform_alerts.c.kind == failures.ALERT_KIND)
        ).scalars().all()
    assert alerts == ["File storage refused an upload: the bucket does not exist."]


def test_an_upload_is_named_from_its_own_tags_and_the_file_name_fills_what_they_lack(cloud_engine):
    from selecta.storage.catalogue_link import named

    tags = {"title": "FRE$H", "artist": "VICTONY", "album": "AFROBEATS HITS",
            "genre": "AFROBEATS", "year": "2026-01-09"}
    assert named("013 Victony FRE$H.flac", tags) == {
        "title": "FRE$H", "artist": "VICTONY", "album": "AFROBEATS HITS", "genre": "AFROBEATS",
        "release_year": 2026,
    }
    assert named("Adekunle Gold - Call on Me.mp3", {"title": "Call On Me"}) == {
        "title": "Call On Me", "artist": "Adekunle Gold"}
    assert named("jam.flac", None) == {"title": "jam", "artist": UNKNOWN_ARTIST}
    assert "release_year" not in named("jam.flac", {"year": "0000"})
    with transaction(cloud_engine, "ws") as conn:
        register_upload(conn, "ws", sha256="b" * 64, file_name="013 Victony FRE$H.flac",
                        duration_s=1.0, codec="flac", sample_rate=44_100, tags=tags)
        row = conn.execute(sa.select(local_songs)).mappings().one()
    assert (row["title"], row["artist"], row["album"], row["genre"], row["release_year"]) == (
        "FRE$H", "VICTONY", "AFROBEATS HITS", "AFROBEATS", 2026)


def test_uploading_again_names_a_song_that_was_named_from_its_file_name(cloud_engine):
    tags = {"title": "FRE$H", "artist": "VICTONY"}
    with transaction(cloud_engine, "ws") as conn:
        register_upload(conn, "ws", sha256="c" * 64, file_name="013 Victony FRE$H.flac",
                        duration_s=1.0, codec="flac", sample_rate=44_100)
        first = conn.execute(sa.select(local_songs.c.title, local_songs.c.artist)).one()
        register_upload(conn, "ws", sha256="c" * 64, file_name="013 Victony FRE$H.flac",
                        duration_s=1.0, codec="flac", sample_rate=44_100, tags=tags)
        again = conn.execute(sa.select(local_songs.c.title, local_songs.c.artist)).all()
    assert tuple(first) == ("013 Victony FRE$H", UNKNOWN_ARTIST)
    assert [tuple(row) for row in again] == [("FRE$H", "VICTONY")]
