"""Tests for SelectaDJ Engine Master Plan Phase 2:
- Directional Camelot +2 whole-tone energy lift
- Per-account SeamMemory weighting in Cloud `planning.pool`
- Opt-in room guest transition learning (`learn_from_guests` + `SeamMemory.learn_crowd_blends`)
"""

from __future__ import annotations

import sqlalchemy as sa
from brain_helpers import song_info
from support.cloud_rooms_fakes import HOST, FakeNowPlaying, make_rooms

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
    # Unticked for a new room (T-20261129-20f7): the host opts in
    assert RoomSettings().learn_from_guests is False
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


def test_advanced_harmonic_rules_and_pro_dj_recipes_produce_valid_scripts():
    from selecta.analysis.key import camelot_diagonal_lift, camelot_power_leap
    from selecta.planner_core.recipes import all_recipes
    from selecta.planner_core.recipes.blend import _low_curves
    from selecta.render.script_json import to_dict

    # +7 Perfect Fifth power leap
    assert camelot_power_leap("8A", "3A") is True
    assert camelot_power_leap("6B", "1B") is True
    assert camelot_power_leap("8A", "3B") is False
    # +1 Minor -> Major brightening diagonal
    assert camelot_diagonal_lift("8A", "9B") is True
    assert camelot_diagonal_lift("12A", "1B") is True
    assert camelot_diagonal_lift("8B", "9A") is False

    # Constant-power bass swap keeps midpoint headroom below linear 0.6 per track
    a_low, b_low = _low_curves(10.0, 0.5)
    assert abs(float(a_low.values[1]) - 0.58) < 1e-6
    assert abs(float(b_low.values[1]) - 0.58) < 1e-6

    recipes = all_recipes()
    a = song_info(1, seed=1, title="Track A", artist="DJ A", bpm=126.0)
    b = song_info(2, seed=2, title="Track B", artist="DJ B", bpm=96.0)
    exit_cue = a.exit_cues()[0]
    entry_cue = b.entry_cues()[0]

    for move_name in ("drop_swap", "hp_tension_cut", "vinyl_brake", "loop_roll_build"):
        assert move_name in recipes
        script = recipes[move_name].make(a, b, exit_cue, entry_cue, 4)
        assert script is not None and script.style == move_name
        serialized = to_dict(script)
        assert serialized["style"] == move_name
        assert serialized["duration"] > 0
        if move_name == "loop_roll_build":
            assert len(script.extras) == 4


def test_all_new_pro_dj_moves_render_and_pass_audio_audit():
    """End-to-end proof that drop_swap, hp_tension_cut, vinyl_brake (varispeed), and
    loop_roll_build render cleanly through selecta.render.engine and pass every audit check."""
    import numpy as np

    from selecta.audit.checks import audit
    from selecta.config import SAMPLE_RATE
    from selecta.planner_core.recipes import all_recipes
    from selecta.render.engine import render

    class _BroadbandResolver:
        def __init__(self) -> None:
            rng = np.random.default_rng(7)
            n = SAMPLE_RATE * 180
            t = np.arange(n, dtype=np.float32) / SAMPLE_RATE
            noise = rng.normal(0, 0.03, (n, 2)).astype(np.float32)
            a_m = (
                0.14 * np.sin(2 * np.pi * 70 * t)
                + 0.14 * np.sin(2 * np.pi * 330 * t)
                + 0.12 * np.sin(2 * np.pi * 880 * t)
                + 0.08 * np.sin(2 * np.pi * 2200 * t)
            )
            b_m = (
                0.14 * np.sin(2 * np.pi * 75 * t)
                + 0.14 * np.sin(2 * np.pi * 350 * t)
                + 0.12 * np.sin(2 * np.pi * 920 * t)
                + 0.08 * np.sin(2 * np.pi * 2400 * t)
            )
            self.data = {
                1: np.stack([a_m, a_m], axis=1) + noise,
                2: np.stack([b_m, b_m], axis=1) + noise,
            }

        def resolve(self, ref, local_path=None):
            return self.data[ref.song]

    a = song_info(1, seed=1, title="Track A", artist="DJ A", bpm=126.0)
    b = song_info(2, seed=2, title="Track B", artist="DJ B", bpm=96.0)
    exit_cue = a.exit_cues()[0]
    entry_cue = b.entry_cues()[0]
    recipes = all_recipes()
    resolver = _BroadbandResolver()

    for move_name in ("drop_swap", "hp_tension_cut", "vinyl_brake", "loop_roll_build"):
        script = recipes[move_name].make(a, b, exit_cue, entry_cue, 4)
        assert script is not None
        rendered = render(script, resolver=resolver)
        report = audit(rendered)
        assert report.passed, f"{move_name} failed audit: {report.failures}"
        assert float(np.max(np.abs(rendered.audio))) <= 0.99


def test_beam_move_variety_avoids_repeating_signature_fx_back_to_back():
    from support.transition_craft_2 import pairs

    from selecta.planner_core.beam import SIGNATURE_FX_MOVES, _best_move, _Cues

    a, b = pairs()["short outro, same tempo"]
    cues = _Cues()
    first = _best_move(a, b, set(SIGNATURE_FX_MOVES), cues)
    assert first is not None and first.recipe.name in SIGNATURE_FX_MOVES
    varied = _best_move(
        a, b, set(SIGNATURE_FX_MOVES), cues, prev_move=first.recipe.name, move_streak=1
    )
    assert varied is not None
    assert varied.recipe.name != first.recipe.name
