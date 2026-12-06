"""A room screen left on for days, and the playing song's cover on it (T-20261125-1b96, -2eb8).

The home screen shows a confident catalogue cover while `rooms.display_covers` is on for the
host, and `rooms.screen_care` sends the margin and the idle dim. A venue's screen shows covers
only once the venue turns its setting on; it is off by default.
"""

from __future__ import annotations

from cloud_party import ALICE

from selecta.business.rooms import social as venue_social
from selecta.catalog import service
from selecta.catalog.schema import (
    catalog_art,
    catalog_lookups,
    catalog_recordings,
    catalog_releases,
    song_catalog_links,
)
from selecta.local_media.schema import local_songs
from selecta.persistence import db_now, new_id, transaction
from selecta.rooms import screen_care
from selecta.rooms.display import DisplayState, DisplayView
from selecta.rooms.ports import SongSummary

pytest_plugins = ("cloud_party",)


def _song(party, *, catalogued: bool = True, choice: str = "auto", hidden: bool = False) -> int:
    workspace_id = party.workspaces[ALICE]
    release, recording, key = new_id(), new_id(), new_id()
    with transaction(party.engine, workspace_id) as conn:
        now = db_now(conn)
        song_id = conn.execute(local_songs.insert().values(
            workspace_id=workspace_id, content_sha256=new_id().ljust(64, "0")[:64],
            title="Cover Song", artist="The Band", duration_s=200.0, created_at=now,
            updated_at=now,
        )).inserted_primary_key[0]
        if not catalogued:
            return int(song_id)
        conn.execute(catalog_lookups.insert().values(
            key=key, query={}, outcome="matched", method="search", confidence=0.95,
            recording_id=recording, release_id=release, candidates=[], created_at=now,
            updated_at=now))
        conn.execute(catalog_recordings.insert().values(
            id=recording, title="Cover Song", artist="The Band", isrcs=[],
            release_ids=[release], fetched_at=now))
        conn.execute(catalog_releases.insert().values(
            id=release, title="The Album", secondary_types=[], fetched_at=now))
        conn.execute(catalog_art.insert().values(
            id=new_id(), release_id=release, source="caa",
            sizes={"500": f"{service.ART_PREFIX}x.jpg"}, content_type="image/jpeg",
            sha256="f" * 64, bytes=10, fetched_at=now, hidden=hidden))
        conn.execute(song_catalog_links.insert().values(
            workspace_id=workspace_id, song_id=song_id, lookup_key=key,
            recording_id=recording, release_id=release, method="search", confidence=0.95,
            choice=choice, created_at=now, updated_at=now))
    return int(song_id)


def _urls(party, song_ids) -> dict[int, str]:
    workspace_id = party.workspaces[ALICE]
    with transaction(party.engine, workspace_id) as conn:
        return screen_care.cover_urls(conn, workspace_id, song_ids)


def test_a_confident_visible_cover_is_served_from_our_own_origin(party):
    matched = _song(party)
    plain = _song(party, catalogued=False)
    tile = _song(party, choice="generated")
    hidden = _song(party, hidden=True)
    found = _urls(party, [matched, plain, tile, hidden])
    assert set(found) == {matched}
    assert found[matched].startswith("/api/catalog/art/") and found[matched].endswith("/500")


def _shown(party, song_id: int | None) -> DisplayView:
    song = None if song_id is None else SongSummary(song_id, "t", "a", 1.0)
    return DisplayView(DisplayState.PAIRED, room_name="R", now_playing=song,
                       room_id=new_id(), workspace_id=party.workspaces[ALICE])


def test_the_screen_adds_the_cover_and_care_only_with_their_flags(party):
    song_id = _song(party)

    def part(on: dict[str, bool]):
        return screen_care.screen_part(lambda _ws: on, lambda: party.engine)

    both = part({screen_care.COVERS: True, screen_care.CARE: True})(_shown(party, song_id))
    assert both["cover_url"].startswith("/api/catalog/art/")
    assert both["screen"] == {"care": True, "dim_after_s": screen_care.DIM_AFTER_S}
    # off, the view is exactly as before
    assert part({})(_shown(party, song_id)) == {}
    # nothing playing: no cover
    assert "cover_url" not in part({screen_care.COVERS: True})(_shown(party, None))
    # a screen that is not showing a room adds nothing
    waiting = DisplayView(DisplayState.WAITING)
    assert part({screen_care.COVERS: True, screen_care.CARE: True})(waiting) == {}


def test_a_venue_screen_shows_covers_only_once_the_venue_says_so():
    assert venue_social.DEFAULTS["screen_covers"] is False
    turned = venue_social.clean_settings({}, {"screen_covers": True})
    assert turned["screen_covers"] is True


# T-20261125-3a03: the playing song's measured tempo in the pulse ----------------------------


def _analysed(party, song_id: int, **values) -> None:
    from selecta.engine_store.schema import analysis

    workspace_id = party.workspaces[ALICE]
    with transaction(party.engine, workspace_id) as conn:
        conn.execute(analysis.insert().values(song_id=song_id, workspace_id=workspace_id,
                                              version=1, **values))


def test_only_a_steady_confident_or_corrected_tempo_is_said(party):
    from selecta.engine_store.schema import song_overrides
    from selecta.rooms import tempo

    workspace_id = party.workspaces[ALICE]
    steady, unsure, wandering, corrected = (_song(party, catalogued=False) for _ in range(4))
    _analysed(party, steady, bpm=124.0, constant_tempo=1, grid_confidence=0.9)
    _analysed(party, unsure, bpm=124.0, constant_tempo=1, grid_confidence=0.2)
    _analysed(party, wandering, bpm=124.0, constant_tempo=0, grid_confidence=0.9)
    _analysed(party, corrected, bpm=62.0, constant_tempo=0, grid_confidence=0.1)
    with transaction(party.engine, workspace_id) as conn:
        conn.execute(song_overrides.insert().values(song_id=corrected, workspace_id=workspace_id,
                                                    bpm=124.0))
        said = {song: tempo.measured_bpm(conn, workspace_id, song)
                for song in (steady, unsure, wandering, corrected)}
    assert said == {steady: 124.0, unsure: None, wandering: None, corrected: 124.0}


def test_the_pulse_carries_the_beat_only_with_the_flag_and_a_playing_song(party):
    from types import SimpleNamespace

    from selecta.rooms import tempo

    workspace_id = party.workspaces[ALICE]
    song_id = _song(party, catalogued=False)
    _analysed(party, song_id, bpm=128.0, constant_tempo=1, grid_confidence=0.8)
    room = SimpleNamespace(workspace_id=workspace_id)
    play = SimpleNamespace(song_id=song_id, started_at=1000.0)
    pulse = SimpleNamespace(play=play, paused=False, live=True)
    with transaction(party.engine, workspace_id) as conn:
        on = tempo.extra(lambda _ws: {tempo.FLAG: True})
        off = tempo.extra(lambda _ws: {})
        assert on(conn, room, pulse) == {"beat": {"bpm": 128.0, "since": 1000.0}}
        assert off(conn, room, pulse) == {}
        assert on(conn, room, SimpleNamespace(play=play, paused=True, live=True)) == {}
        assert on(conn, room, SimpleNamespace(play=None, paused=False, live=True)) == {}
