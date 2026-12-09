"""`library.clean_titles`: one title cleaner, used at import, at display and by the repair."""

from __future__ import annotations

import pytest
import sqlalchemy as sa

from selecta import flags
from selecta.local_media.schema import local_songs
from selecta.persistence import make_engine
from selecta.persistence.migrate import upgrade
from selecta.storage import clean_titles_repair
from selecta.storage.catalogue_link import UNKNOWN_ARTIST, clean_names, named

CASES = [
    # (title, artist) as tagged -> as shown
    (("42 - Rihanna - S&M", ""), ("S&M", "Rihanna")),
    (("Rihanna - S&M", "42"), ("S&M", "Rihanna")),
    (("42 - Rihanna - S&M", UNKNOWN_ARTIST), ("S&M", "Rihanna")),
    (("34. Coolio, L.V. - Gangsta's Paradise (feat. L.V.)", "Coolio, L.V."),
     ("Gangsta's Paradise (feat. L.V.)", "Coolio, L.V.")),
    (("34. Coolio, L.V. - Gangsta's Paradise (feat. L.V.)", "Coolio"),
     ("Gangsta's Paradise (feat. L.V.)", "Coolio")),
    (("WHAT DO I KNOW", "JOSHUA BARAKA"), ("What Do I Know", "Joshua Baraka")),
    (("JOSHUA BARAKA - WHAT DO I KNOW", UNKNOWN_ARTIST), ("What Do I Know", "Joshua Baraka")),
    (("04_Ye", "Burna Boy"), ("Ye", "Burna Boy")),
    (("Glass", "21 Savage"), ("Glass", "21 Savage")),
    (("21 Questions", "50 Cent"), ("21 Questions", "50 Cent")),
    (("Making Plans for Nigel", "XTC"), ("Making Plans for Nigel", "XTC")),
    (("Song", "DND"), ("Song", "DND")),
    (("DON'T STOP (DJ MIX)", "AC/DC"), ("Don't Stop (DJ Mix)", "AC/DC")),
    (("1999", "Prince"), ("1999", "Prince")),
    (("Tiesto Anthem - Remix", "Tiesto"), ("Tiesto Anthem - Remix", "Tiesto")),
    (("Other Artist - Song", "Tiesto"), ("Other Artist - Song", "Tiesto")),
]


@pytest.mark.parametrize(("given", "shown"), CASES)
def test_clean_names(given, shown) -> None:
    assert clean_names(*given) == shown


def test_an_upload_is_named_clean_and_the_flag_off_keeps_its_tags() -> None:
    tags = {"title": "WHAT DO I KNOW", "artist": "04 - JOSHUA BARAKA"}
    try:
        found = named("x.mp3", tags)
        assert (found["title"], found["artist"]) == ("What Do I Know", "Joshua Baraka")
        flags.use("-library.clean_titles")
        found = named("x.mp3", tags)
        assert (found["title"], found["artist"]) == ("WHAT DO I KNOW", "04 - JOSHUA BARAKA")
    finally:
        flags.use(None)


def test_lucy_names_a_stored_song_clean() -> None:
    from selecta.lucy.cloud_actions_run import song_words

    class Mixes:
        def songs_by_id(self, ids):
            return {7: {"title": "42 - Rihanna - S&M", "artist": "Unknown artist"}}

    try:
        assert song_words(Mixes(), 7) == {"title": "S&M", "artist": "Rihanna"}
        flags.use("-library.clean_titles")
        assert song_words(Mixes(), 7) == {"title": "42 - Rihanna - S&M",
                                          "artist": "Unknown artist"}
    finally:
        flags.use(None)


def test_the_repair_counts_first_and_writes_only_when_asked(tmp_path) -> None:
    engine = make_engine(f"sqlite:///{tmp_path / 'repair.sqlite'}")
    upgrade(engine)
    with engine.begin() as conn:
        conn.exec_driver_sql(
            "INSERT INTO users (id, auth_subject, email_verified, timezone, age_confirmed, "
            "created_at) VALUES ('user-1', 'test|clean', 1, 'Europe/London', 1, 1)")
        conn.exec_driver_sql(
            "INSERT INTO workspaces (id, name, kind, owner_user_id, created_at) "
            "VALUES ('ws-1', 'Personal', 'personal', 'user-1', 2)")
        for sha, title, artist in [("a", "42 - Rihanna - S&M", UNKNOWN_ARTIST),
                                   ("b", "WHAT DO I KNOW", "JOSHUA BARAKA"),
                                   ("c", "Glass", "21 Savage")]:
            conn.execute(local_songs.insert().values(
                workspace_id="ws-1", content_sha256=sha * 64, title=title, artist=artist,
                created_at=3, updated_at=3))

    def stored() -> dict[str, tuple[str, str]]:
        with engine.connect() as conn:
            rows = conn.execute(sa.select(local_songs.c.content_sha256, local_songs.c.title,
                                          local_songs.c.artist))
            return {sha[:1]: (title, artist) for sha, title, artist in rows}

    before = stored()
    with engine.begin() as conn:
        changes = clean_titles_repair.plan(conn)
    assert len(changes) == 2
    assert stored() == before  # the dry run wrote nothing
    with engine.begin() as conn:
        assert clean_titles_repair.repair(conn, changes) == 2
    assert stored() == {"a": ("S&M", "Rihanna"), "b": ("What Do I Know", "Joshua Baraka"),
                        "c": ("Glass", "21 Savage")}
    with engine.begin() as conn:
        assert clean_titles_repair.plan(conn) == []
    engine.dispose()
