"""Move variations (`planner_core/variations`, the `vary.*` flags; see
docs/research/move-variations.md).

The choosers are checked on hand-made facts (`Moment`), two moments per move that call for
different variations. The recipes are checked on synthetic songs: today's choice in every
dimension rebuilds today's script exactly, every variation makes a script both engines play, and
the same pair always gets the same variation.
"""

from __future__ import annotations

import dataclasses
import itertools
import random

import pytest
from brain_helpers import song_info

from selecta import flags
from selecta.analysis.song import Cue
from selecta.planner_core import variations
from selecta.planner_core.recipes import all_recipes
from selecta.planner_core.variations import blends, exits, voice
from selecta.planner_core.variations.moment import Moment
from selecta.render import engine, script_json
from selecta.render.script import FX_KEY, needs

ALL_ON = {flag: True for flag in variations.FLAGS.values()}
ALL_OFF = {flag: False for flag in variations.FLAGS.values()}
MOVES_ON = {"move.backspin": True, "move.reverse_reverb": True}

NEUTRAL = Moment(
    bpm_a=120.0,
    bpm_b=120.0,
    beat_a=0.5,
    beat_b=0.5,
    bar_a=2.0,
    bar_b=2.0,
    bars=16,
    gap=0.0,
    family_change=False,
    playbook="pop_open_format",
    a_energy=0.5,
    a_trend=0.0,
    b_energy=0.5,
    lift=0.0,
    b_kind="phrase",
    b_hits=False,
    a_sings_end=0.4,
    a_sings_overlap=0.4,
    a_line_start=None,
    b_sings_in=0.4,
    b_runway=0.5,
    b_pickup=None,
    a_sub=0.45,
    b_sub=0.45,
    a_low=0.3,
    b_low=0.3,
    a_bright=1800.0,
    b_bright=1800.0,
    outro=False,
    phrase_line=False,
    a_voice_bars=2,
)


def _at(**changes) -> Moment:
    return dataclasses.replace(NEUTRAL, **changes)


@pytest.fixture(autouse=True)
def _fresh_cache():
    variations._CACHE.clear()
    yield
    variations._CACHE.clear()


# --- flags ---------------------------------------------------------------------------------------


HEARD = frozenset(
    {"acapella_out", "backspin", "echo_out", "filter_sweep", "hp_tension_cut", "loop_roll_build"}
    | {"low_duck", "reverse_reverb", "tone_match", "vinyl_brake"}
    | {"delay_throw", "drop_swap", "reverb_wash"}
)
"""Moves whose variations the owner rated on reels move-variations-1 and -2 (2026-12-04), with
the choices rated bad taken out. The bass swap's two-beat gap waits for its rating."""


def test_the_variation_flags_ship_as_the_listening_left_them_and_need_their_moves():
    registry = flags.registry()
    for move, flag in variations.FLAGS.items():
        assert flag in registry, flag
        assert flags.on(flag) is (move in HEARD), flag
        needed = {"low_duck": "render.low_duck", "tone_match": "render.tone_match"}.get(
            move, f"move.{move}"
        )
        assert needed in registry[flag].requires, flag


def test_with_a_flag_off_there_is_no_variation():
    a, b = _song(1), _song(2, bpm=140.0)
    with flags.bound({**MOVES_ON, "vary.backspin": False}):
        assert variations.choose("backspin", a, b, _cue(a, 32), _cue(b, 8), 0) is None
        assert variations.scoring_bonus("backspin", a, b, _cue(a, 32), _cue(b, 8), 0) == (0.0, "")


# --- the choosers --------------------------------------------------------------------------------


def test_with_nothing_to_go_on_every_move_plays_as_today():
    for move, chooser in variations._choosers().items():
        found = chooser(NEUTRAL)
        assert found is not None and found.standard and found.name == "standard", move
        # a brake's length is weighed by how near it comes to the moment's ideal stop, so even
        # today's carries a little evidence against it
        assert found.fit <= variations.STANDARD_FIT + 1e-9, move
        assert found.fit >= variations.STANDARD_FIT - 0.03, move
    assert blends.low_duck(0.45, 0.45, 120.0).standard
    assert blends.tone_match(3.0, False).standard


def test_a_backspin_into_a_drop_rips_and_one_out_of_a_voice_is_dragged():
    rip = exits.backspin(_at(bpm_a=130.0, b_hits=True, lift=0.1, a_energy=0.75, a_sings_end=0.1))
    assert rip["spin_beats"] == 0.5 and rip["throw"] == 5.0 and rip["drag"] == 0.0
    dragged = exits.backspin(_at(a_sings_end=0.8, a_trend=-0.1, outro=True))
    assert dragged["drag"] > 0.0 and dragged["throw"] == 2.0
    assert "dragged" in dragged.words
    landing = exits.backspin(_at(b_pickup=0.75))
    assert landing["pickup_beats"] == 0.75 and "pickup" in landing.words


def test_a_brake_into_a_drop_stops_by_hand_and_one_out_of_an_outro_powers_down_slowly():
    hand = exits.vinyl_brake(_at(bpm_a=128.0, beat_a=60 / 128, b_hits=True, lift=0.05))
    assert hand["curve"] == "hand" and hand["brake_beats"] == 1.0
    slow = exits.vinyl_brake(_at(bpm_a=95.0, beat_a=60 / 95, outro=True, a_trend=-0.1))
    assert slow["curve"] == "slow" and slow["lowpass_to"] == 500.0
    assert slow["brake_beats"] in {2.0, 4.0}


def test_a_swell_into_a_drop_is_a_dark_reversed_kick_and_one_into_a_voice_is_airy():
    kick = exits.reverse_reverb(
        _at(b_kind="drop", b_hits=True, b_low=0.45, b_sings_in=0.1, b_runway=1.0)
    )
    assert kick["source_beats"] == 0.5 and kick["damping"] == 0.6
    sung = exits.reverse_reverb(_at(b_sings_in=0.8, b_runway=0.1, b_bright=2800.0))
    assert sung["source_beats"] == 2.0 and sung["damping"] == 0.3


def test_vocals_out_plays_the_whole_last_line_and_stops_dead_into_a_drop():
    line = voice.acapella_out(_at(a_line_start=2.05, a_sings_end=0.8))
    assert line["alone_bars"] == 1.0
    hit = voice.acapella_out(_at(b_hits=True, lift=0.1, a_energy=0.7))
    assert hit["band_exit"] == "stop"
    calm = voice.acapella_out(_at(a_trend=-0.1, lift=-0.1, outro=True, b_runway=1.0))
    assert calm["band_exit"] == "filter" and calm["voice_out"] == "echo"
    assert voice.acapella_out(_at(a_voice_bars=None)) is None


def test_an_echo_follows_the_tempo_and_rings_as_long_as_b_leaves_room():
    fast = exits.echo_out(_at(bpm_a=145.0, beat_a=60 / 145, b_runway=0.2))
    assert fast["tail"] == "short"
    assert fast["echo_beats"] in {None, 0.5}
    slow = exits.echo_out(_at(bpm_a=90.0, beat_a=60 / 90, b_runway=1.0, a_trend=-0.1))
    assert slow["tail"] == "long"
    word = exits.echo_out(_at(a_line_start=1.2, a_sings_end=0.7))
    assert word["send"] == "word"
    thin = exits.echo_out(_at(b_sub=0.7))
    assert thin["colour"] == "thin"


def test_a_throw_into_a_waiting_song_rings_on():
    few = exits.delay_throw(_at(b_runway=0.1))
    many = exits.delay_throw(_at(b_runway=1.0))
    assert few["repeats"] == "few" and many["repeats"] == "many"


def test_a_wash_across_a_jump_is_a_hall_and_before_a_voice_keeps_its_shape():
    hall = exits.reverb_wash(_at(gap=0.2, a_trend=-0.1, b_runway=0.9))
    assert hall["decay"] == 2.6
    # a small room washing only the last beat, brighter, was rated bad (move-variations-2)
    soon = exits.reverb_wash(_at(b_runway=0.1, a_bright=1000.0))
    assert soon["decay"] is None and soon["send_beats"] == 2.0 and soon["damping"] == 0.45


def test_a_filter_sweep_darkens_into_a_calmer_song_and_waits_for_a_voice():
    dark = blends.filter_sweep(_at(lift=-0.1))
    assert dark["direction"] == "darken"
    late = blends.filter_sweep(_at(a_sings_overlap=0.7))
    assert late["late"] is True and late["direction"] == "thin"
    unfiltered = blends.filter_sweep(_at(b_bright=1000.0, b_energy=0.3))
    assert unfiltered["filter_b"] is False


def test_a_bass_swap_leaves_a_gap_before_a_heavy_drop_and_trades_slowly_in_trance():
    gap = blends.bass_swap_blend(_at(b_hits=True, lift=0.05, a_sub=0.7, b_sub=0.7))
    assert gap["trade"] == "gap"
    slow = blends.bass_swap_blend(_at(playbook="trance_prog", a_sub=0.2, b_sub=0.2, gap=0.01))
    assert slow["trade"] == "slow" and slow["trade_beats"] == 16.0
    one = blends.bass_swap_blend(
        _at(b_hits=True, lift=0.05, a_sub=0.7, b_sub=0.7, one_drummer=True)
    )
    assert one.standard
    short = blends.bass_swap_blend(_at(bars=4, b_hits=True, lift=0.05, a_sub=0.7, b_sub=0.7))
    assert short["trade"] == "line"


def test_a_filter_drop_builds_for_four_bars_into_a_big_lift_and_stays_clean_on_a_voice():
    build = exits.hp_tension_cut(_at(phrase_line=True, a_sings_end=0.1, lift=0.12))
    assert build["sweep_bars"] == 4 and build["top_hz"] == 900.0
    clean = exits.hp_tension_cut(_at(a_bright=3000.0))
    assert clean["lift"] == 0.0


def test_a_roll_slows_for_words_and_doubles_into_a_drop():
    slower = exits.loop_roll_build(_at(bpm_a=92.0, beat_a=60 / 92, a_sings_end=0.8))
    assert slower["roll"] == "slower"
    longer = exits.loop_roll_build(_at(b_kind="drop", lift=0.12, a_sings_end=0.1))
    assert longer["roll"] == "two_bar"


def test_a_drop_swap_breathes_to_the_tempo_and_dry_out_of_a_loud_song():
    short = exits.drop_swap(_at(bpm_a=92.0, beat_a=60 / 92))
    assert short["breath_beats"] == 0.5
    # a two-beat breath was rated bad (move-variations-2): into a strong drop it stays a beat
    strong = exits.drop_swap(_at(bpm_a=128.0, beat_a=60 / 128, b_kind="drop", lift=0.1))
    assert strong["breath_beats"] == 1.0
    dry = exits.drop_swap(_at(a_energy=0.8, a_sings_end=0.1))
    assert dry["breath"] == "dry"


def test_the_duck_and_tone_match_follow_the_bass_and_the_tone_gap():
    assert blends.low_duck(0.7, 0.7, 120.0)["depth_db"] == 5.0
    assert blends.low_duck(0.2, 0.2, 120.0)["depth_db"] == 2.5
    assert blends.low_duck(0.45, 0.45, 145.0)["release_steps"] == 32
    assert blends.tone_match(1.0, False)["share"] == 0.35
    assert blends.tone_match(6.0, True)["share"] == 0.65


def test_a_variations_bonus_is_small_either_way():
    rng = random.Random(7)
    for _ in range(300):
        moment = _at(
            bpm_a=rng.uniform(80, 175),
            lift=rng.uniform(-0.3, 0.3),
            a_trend=rng.uniform(-0.2, 0.2),
            a_energy=rng.uniform(0, 1),
            a_sings_end=rng.uniform(0, 1),
            a_sings_overlap=rng.uniform(0, 1),
            b_sings_in=rng.uniform(0, 1),
            b_runway=rng.uniform(0, 1),
            b_hits=rng.random() < 0.5,
            b_kind=rng.choice(["drop", "chorus", "verse", "phrase"]),
            a_sub=rng.uniform(0, 1),
            b_sub=rng.uniform(0, 1),
            a_bright=rng.uniform(800, 3500),
            b_bright=rng.uniform(800, 3500),
            gap=rng.uniform(0, 0.3),
            outro=rng.random() < 0.3,
            phrase_line=rng.random() < 0.5,
            b_pickup=rng.choice([None, 0.5, 1.0]),
            a_line_start=rng.choice([None, 1.0, 2.0, 4.0]),
        )
        for move, chooser in variations._choosers().items():
            found = chooser(moment)
            if found is None:
                continue
            bonus = variations.VARIATION_WEIGHT * (found.fit - variations.STANDARD_FIT)
            assert -0.07 <= bonus <= 0.04, (move, found.name, bonus)


# --- the recipes ---------------------------------------------------------------------------------


def _song(song_id: int, bpm: float = 120.0, family: str = "dance"):
    made = song_info(song_id, song_id + 2, title=f"song {song_id}", artist="test", bpm=bpm)
    return dataclasses.replace(made, family=family)


def _cue(song, bar: int, kind: str = "phrase") -> Cue:
    return Cue(bar, song.bar_time(bar), kind, 0.9, 4)


def _cases():
    """(move, a, b, exit cue, entry cue, bars) the synthetic songs can make."""
    a, far, near = _song(1), _song(2, bpm=140.0), _song(3, bpm=121.0)
    for move in (
        "backspin",
        "reverse_reverb",
        "vinyl_brake",
        "echo_out",
        "reverb_wash",
        "drop_swap",
        "hp_tension_cut",
        "loop_roll_build",
    ):
        yield move, a, far, _cue(a, 32), _cue(far, 8), 0
    for move in ("bass_swap_blend", "filter_sweep"):
        yield move, a, near, _cue(a, 32), _cue(near, 8), 16


def _make(move, a, b, exit_cue, entry_cue, bars):
    return all_recipes()[move].make(a, b, exit_cue, entry_cue, bars)


def _without_record(script) -> dict:
    data = script_json.to_dict(script)
    data["meta"].pop(variations.META_KEY, None)
    return data


@pytest.mark.parametrize("case", list(_cases()), ids=lambda case: case[0])
def test_todays_choice_in_every_dimension_rebuilds_todays_script(case, monkeypatch):
    move = case[0]
    with flags.bound({**MOVES_ON, **ALL_OFF}):
        today = script_json.to_dict(_make(*case))
    monkeypatch.setattr(variations, "pick", lambda choices: choices[0])
    with flags.bound({**MOVES_ON, **ALL_ON}):
        made = _make(*case)
    assert made.meta[variations.META_KEY][move]["name"] == "standard"
    assert _without_record(made) == today


@pytest.mark.parametrize("case", list(_cases()), ids=lambda case: case[0])
def test_every_variation_makes_a_script_both_engines_play(case, monkeypatch):
    move = case[0]
    seen: set[str] = set()
    for pick_at in range(4):
        variations._CACHE.clear()
        monkeypatch.setattr(
            variations, "pick", lambda choices, k=pick_at: choices[min(k, len(choices) - 1)]
        )
        with flags.bound({**MOVES_ON, **ALL_ON}):
            made = _make(*case)
        assert made is not None, (move, pick_at)
        assert engine.lacking(made) == frozenset(), (move, pick_at)
        assert needs(made) <= engine.PLAYS
        again = script_json.from_dict(script_json.to_dict(made))
        assert script_json.to_dict(again) == script_json.to_dict(made)
        recorded = made.meta.get(variations.META_KEY, {}).get(move)
        if recorded is not None:
            seen.add(recorded["name"])
    assert len(seen) >= 2, (move, seen)


def test_a_dragged_spin_or_a_hand_brake_needs_an_engine_that_plays_it(monkeypatch):
    a, b = _song(1), _song(2, bpm=140.0)
    monkeypatch.setattr(
        variations, "pick", lambda choices: next((c for c in choices if not c.standard), choices[0])
    )
    with flags.bound({**MOVES_ON, **ALL_ON}):
        spun = _make("backspin", a, b, _cue(a, 32), _cue(b, 8), 0)
        braked = _make("vinyl_brake", a, b, _cue(a, 32), _cue(b, 8), 0)
    assert spun.meta[FX_KEY]["backspin"]["drag"] > 0.0
    assert {"backspin", "spin_drag"} <= needs(spun)
    assert braked.meta[FX_KEY]["vinyl_brake"]["power"] != 2.0
    assert {"vinyl_brake", "brake_curve"} <= needs(braked)
    older = engine.PLAYS - {"spin_drag", "brake_curve"}
    assert not needs(spun) <= older and not needs(braked) <= older


def test_the_same_pair_always_gets_the_same_variation():
    a, b = _song(1), _song(2, bpm=140.0)
    with flags.bound({**MOVES_ON, **ALL_ON}):
        first = [
            variations.choose(move, a, b, _cue(a, 32), _cue(b, 8), bars)
            for move, bars in itertools.product(variations._choosers(), (0, 16))
        ]
        variations._CACHE.clear()
        second = [
            variations.choose(move, a, b, _cue(a, 32), _cue(b, 8), bars)
            for move, bars in itertools.product(variations._choosers(), (0, 16))
        ]
    assert first == second


def test_a_kept_answer_is_not_reused_once_a_flag_changes():
    a, b = _song(1), _song(2, bpm=140.0)
    with flags.bound({**MOVES_ON, **ALL_ON}):
        assert variations.choose("backspin", a, b, _cue(a, 32), _cue(b, 8), 0) is not None
    with flags.bound({**MOVES_ON, "vary.backspin": False}):
        assert variations.choose("backspin", a, b, _cue(a, 32), _cue(b, 8), 0) is None
