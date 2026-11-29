"""Tests for SelectaDJ Engine Master Plan Phase 2:
- Directional Camelot +2 whole-tone energy lift
- Per-account SeamMemory weighting in Cloud `planning.pool`
- Opt-in room guest transition learning (`learn_from_guests` + `SeamMemory.learn_crowd_blends`)
"""

from __future__ import annotations

import sqlalchemy as sa
from brain_helpers import song_info
from test_cloud_rooms_fakes import HOST, FakeNowPlaying, make_rooms

from selecta.analysis.key import camelot_energy_boost
from selecta.cloud_brain import planning
from selecta.persistence import make_engine, migrate
from selecta.planner_core.memory import RULES_VERSION, SeamMemory
from selecta.rooms import plays, reactions
from selecta.rooms.ports import NowPlaying
from selecta.rooms.settings import RoomSettings
from selecta.rooms.social_schema import crowd_marks


class _Deck(FakeNowPlaying):
    def __init__(self, catalog) -> None:
        super().__init__()
        self.catalog = catalog
        self.index = 0

    def now_playing(self, workspace_id: str) -> NowPlaying:
        song = self.catalog.songs[self.index + 1]
        return NowPlaying(song, (), "playing", "mix", self.index, 2.0)


def test_camelot_energy_boost_is_directional_clockwise_plus_two():
    assert camelot_energy_boost("8A", "10A") is True
    assert camelot_energy_boost("11A", "1A") is True
    assert camelot_energy_boost("12B", "2B") is True
    # Counter-clockwise -2 or mode switch is not a +2 energy lift
    assert camelot_energy_boost("10A", "8A") is False
    assert camelot_energy_boost("8A", "10B") is False
    assert camelot_energy_boost("8A", "9A") is False


def test_seam_memory_adapts_cloud_candidate_pool_and_learns_crowd_blends():
    a = song_info(1, seed=1, title="Song 1", artist="Artist 1", bpm=122.0)
    b = song_info(2, seed=2, title="Song 2", artist="Artist 2", bpm=122.0)

    baseline = planning.pool(a, b)
    assert len(baseline) >= 2
    top_move = baseline[0].recipe.name

    # Disliking the top move on this pair pushes it down so another move takes over
    disliked = SeamMemory.from_states(
        [
            {
                "status": "ready",
                "rules": RULES_VERSION,
                "request": {"a": 1, "b": 2},
                "style": top_move,
                "passed": True,
                "rating": "bad",
            }
        ]
    )
    adapted = planning.pool(a, b, memory=disliked)
    assert adapted[0].recipe.name != top_move
    assert disliked.taste_map()[top_move] < 1.0

    # Opt-in crowd blends lift pair_value and clean moves without overriding personal dislikes
    mem = SeamMemory.from_states(
        [
            {
                "status": "ready",
                "rules": RULES_VERSION,
                "request": {"a": 1, "b": 2},
                "style": "filter_sweep",
                "passed": True,
            }
        ]
    )
    mem.learn_crowd_blends([(1, 2, 2), (3, 4, 1)])
    assert mem.pair_value(3, 4) > 0.0
    assert mem.taste("filter_sweep") > 1.0
    assert mem.summary()["crowd_blends"] == 2

    # Personal dislike still wins over crowd love for the same pair
    disliked.learn_crowd_blends([(1, 2, 5)])
    assert disliked.pair_value(1, 2) == -1.0


def test_room_learn_from_guests_toggle_controls_crowd_marks(tmp_path):
    # Default is True (opt-in on by default, host can switch off)
    assert RoomSettings().learn_from_guests is True
    assert RoomSettings.from_json({"learn_from_guests": False}).learn_from_guests is False

    def run_room(db_name: str, learn_from_guests: bool) -> tuple[int, list]:
        engine = make_engine(f"sqlite:///{tmp_path / db_name}")
        migrate.upgrade(engine)
        try:
            rooms = make_rooms(engine)
            deck = _Deck(rooms.catalog)
            rooms.now_playing = deck
            opened = rooms.open_room(
                HOST,
                "Test Room",
                settings={"learn_from_guests": learn_from_guests, "reactions": True},
                now=1000.0,
            )
            joined = rooms.join(opened.code, rooms.hash_ip("203.0.113.1"), now=1001.0)
            with engine.begin() as conn:
                plays.observe(conn, opened.room, deck.now_playing(HOST), 1002.0)
            deck.index = 1
            with engine.begin() as conn:
                play = plays.observe(conn, opened.room, deck.now_playing(HOST), 1006.0)
            assert play is not None
            updated = reactions.react(rooms, joined.guest_token, "blend", play.id, now=1008.0)
            with engine.connect() as conn:
                marks = conn.execute(sa.select(crowd_marks)).mappings().all()
            return updated.blends, list(marks)
        finally:
            engine.dispose()

    # Room with learn_from_guests=False: live play counts work, crowd_marks stays empty
    blends_off, marks_off = run_room("isolated.sqlite", learn_from_guests=False)
    assert blends_off == 1
    assert marks_off == []

    # Room with learn_from_guests=True: blend tap writes to crowd_marks
    blends_on, marks_on = run_room("learning.sqlite", learn_from_guests=True)
    assert blends_on == 1
    assert len(marks_on) == 1
    assert marks_on[0]["song_id"] == 1 and marks_on[0]["next_song_id"] == 2
