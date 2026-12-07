"""cb91: imported titles lose the file's track number and a repeat of their own artist."""

from __future__ import annotations

import sqlalchemy as sa

from selecta.local_media import store
from selecta.local_media.schema import local_songs
from selecta.persistence import make_engine
from selecta.persistence.migrate import upgrade
from selecta.storage.catalogue_link import UNKNOWN_ARTIST, named, tidy_title


def test_tidy_title_strips_a_track_number_and_the_song_s_own_artist() -> None:
    assert tidy_title("019 - Tiesto - Beautiful Places", "Tiesto") == "Beautiful Places"
    assert tidy_title("07. tiesto \u2013 Lethal Industry", "Tiesto") == "Lethal Industry"
    assert tidy_title("01 - Intro", "Burna Boy") == "Intro"
    # what a person might call a song is kept
    assert tidy_title("Beautiful Places", "Tiesto") == "Beautiful Places"
    assert tidy_title("21 Questions", "50 Cent") == "21 Questions"
    assert tidy_title("Other Artist - Song", "Tiesto") == "Other Artist - Song"
    assert tidy_title("Tiesto", "Tiesto") == "Tiesto"
    assert tidy_title("1999", "Prince") == "1999"
    assert tidy_title("Song - Remix", UNKNOWN_ARTIST) == "Song - Remix"


def test_an_upload_s_tagged_title_is_tidied() -> None:
    found = named("x.mp3", {"title": "019 - Tiesto - Beautiful Places", "artist": "Tiesto"})
    assert (found["title"], found["artist"]) == ("Beautiful Places", "Tiesto")


def _seed(engine, rows: list[tuple[str, str, str]]) -> None:
    with engine.begin() as conn:
        conn.exec_driver_sql(
            "INSERT INTO users (id, auth_subject, email_verified, timezone, age_confirmed, "
            "created_at) VALUES ('user-1', 'test|tidy', 1, 'Europe/London', 1, 1)")
        conn.exec_driver_sql(
            "INSERT INTO workspaces (id, name, kind, owner_user_id, created_at) "
            "VALUES ('ws-1', 'Personal', 'personal', 'user-1', 2)")
        for sha, title, artist in rows:
            conn.execute(local_songs.insert().values(
                workspace_id="ws-1", content_sha256=sha, title=title, artist=artist,
                created_at=3, updated_at=3))


def _titles(engine) -> dict[str, str]:
    with engine.connect() as conn:
        rows = conn.execute(sa.select(local_songs.c.content_sha256, local_songs.c.title))
        return {sha[:1]: title for sha, title in rows}


def test_registration_tidies_a_device_s_title(tmp_path) -> None:
    engine = make_engine(f"sqlite:///{tmp_path / 'register.sqlite'}")
    upgrade(engine)
    _seed(engine, [])
    with engine.begin() as conn:
        store.register_songs(conn, "ws-1", [{
            "content_sha256": "a" * 64, "title": "019 - Tiesto - Beautiful Places",
            "artist": "Tiesto"}])
    assert _titles(engine) == {"a": "Beautiful Places"}


def test_the_backfill_tidies_old_rows_and_leaves_the_rest(tmp_path) -> None:
    engine = make_engine(f"sqlite:///{tmp_path / 'backfill.sqlite'}")
    upgrade(engine, "dv0475sleep01")
    _seed(engine, [
        ("a" * 64, "019 - Tiesto - Beautiful Places", "Tiesto"),
        ("b" * 64, "My own name for it", "Tiesto"),
        ("c" * 64, "21 Questions", "50 Cent"),
    ])
    upgrade(engine)
    assert _titles(engine) == {
        "a": "Beautiful Places", "b": "My own name for it", "c": "21 Questions"}
