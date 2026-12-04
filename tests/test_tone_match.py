"""Tone match (`render.tone_match`, lane L5): the tone bars, how a song reads its tone, and the
finishing pass that eases B's bass and treble toward A's through the overlap and back.

Pure: synthetic power and synthetic songs (tests/brain_helpers.py), no audio is read, so every
test here is quick. The browser's half is web/src/dsp/analysis/toneBars.test.ts and the
device-analysis goldens; the render parity is the `tone-match` device-render golden.
"""

from __future__ import annotations

import base64
import io
import json
from dataclasses import replace

import numpy as np
import pytest
from brain_helpers import facts_body, sha_for, song_info

from selecta import flags
from selecta.analysis.features import TONE_DB_RANGE, tone_bars
from selecta.analysis.song import EXTRA_BAR_ARRAYS, Cue, SongInfo, song_arrays
from selecta.cloud_brain.facts_routes import parse_facts
from selecta.engine_store import facts as song_facts
from selecta.planner_core import tone_match
from selecta.planner_core.finish import finish
from selecta.planner_core.recipes.blend import bass_swap_blend
from selecta.render.script import Curve


@pytest.fixture(autouse=True)
def _the_standard_share():
    """The pass is tested at its standard share, half the gap. `vary.tone_match` (on since the
    owner's reel) picks another share for some pairs; its own test below turns it on."""
    flags.use("-vary.tone_match")
    yield
    flags.use(None)


# --- the tone bars ------------------------------------------------------------------------------


def test_tone_bars_read_each_bars_bands_against_its_middle():
    frequencies = np.array([50.0, 150.0, 199.9, 200.0, 1000.0, 2499.0, 2500.0, 8000.0])
    frames = 6
    power = np.zeros((frequencies.size, frames), dtype=np.float32)
    # bar 0: bass 10x the middle, treble a tenth of it; bar 1 silent; bar 2 past the range
    power[0:3, 0:2] = 10.0 / 3
    power[3:6, 0:2] = 1.0 / 3
    power[6:8, 0:2] = 0.1 / 2
    power[0:3, 4:6] = 1e6
    power[3:6, 4:6] = 1.0 / 3
    low, high = tone_bars(power, frequencies, np.array([0, 2, 4, 6]))
    assert low.dtype == np.float32 and high.dtype == np.float32
    assert low == pytest.approx([10.0, 0.0, TONE_DB_RANGE[1]], abs=1e-4)
    assert high == pytest.approx([-10.0, 0.0, TONE_DB_RANGE[0]], abs=1e-4)


# --- a song's tone ------------------------------------------------------------------------------


def _toned(song: SongInfo, low: float, high: float, level: float = -12.0) -> SongInfo:
    bars = song.bar_starts.size
    return replace(
        song,
        tone_low_bars=np.full(bars, low, dtype=np.float32),
        tone_high_bars=np.full(bars, high, dtype=np.float32),
        rms_db_bars=np.full(bars, level, dtype=np.float32),
    )


def _song(song_id: int, seed: int) -> SongInfo:
    return song_info(song_id, seed, title=f"Song {seed}", artist="Synth")


def test_a_song_reads_its_tone_from_its_loud_bars():
    song = _song(1, 1)
    assert song.tone(0, 8) is None  # no tone facts: no opinion
    toned = _toned(song, 4.0, -18.0)
    assert toned.tone(0, 8) == pytest.approx((4.0, -18.0))
    # the median, and a bar far quieter than the song's loudest is left out
    low = toned.tone_low_bars.copy()
    low[:3] = [0.0, 8.0, 9.0]
    level = toned.rms_db_bars.copy()
    level[1:3] = -60.0
    mixed = replace(toned, tone_low_bars=low, rms_db_bars=level)
    assert mixed.tone(0, 5)[0] == pytest.approx(4.0)
    # fewer than two loud bars there, or a span off the end: no opinion
    assert mixed.tone(1, 3) is None
    assert toned.tone(toned.bar_starts.size - 1, toned.bar_starts.size + 8) is None
    assert toned.tone(-4, 2) == pytest.approx((4.0, -18.0))


def test_the_planner_reads_the_tone_bars_only_with_a_flag_that_wants_them():
    assert {"tone_low_bars", "tone_high_bars"} <= set(EXTRA_BAR_ARRAYS)
    with flags.bound({"render.tone_match": True}):
        assert "tone_low_bars" in song_arrays()
    off = {
        "render.tone_match": False,
        "planner.smart_routing": False,
        "planner.move_shaping": False,
    }
    with flags.bound(off):
        assert "tone_low_bars" not in song_arrays()


# --- the account takes them ---------------------------------------------------------------------


def _with_tone(values: np.ndarray) -> dict:
    body = facts_body(1, sha=sha_for(1), implementation="web-dsp-2+web-onset-comb-beats-1")
    bars = body["arrays"]["bar_starts"]["shape"][0]
    data = np.resize(np.asarray(values, dtype="<f4"), bars)
    wire = {"dtype": "<f4", "shape": [bars], "data": base64.b64encode(data.tobytes()).decode()}
    body["arrays"]["tone_low_bars"] = wire
    body["arrays"]["tone_high_bars"] = dict(wire)
    return body


def test_the_account_takes_the_tone_bars_within_their_range():
    facts, _, _ = parse_facts(json.dumps(_with_tone(np.array([6.0, -14.0]))).encode())
    song_facts.check(facts, 200.0)
    assert facts.arrays["tone_low_bars"].dtype == np.float32
    for bad in (41.0, -40.5):
        facts, _, _ = parse_facts(json.dumps(_with_tone(np.array([bad]))).encode())
        with pytest.raises(song_facts.FactsRefused) as refused:
            song_facts.check(facts, 200.0)
        assert refused.value.code == "out_of_range"
    stored = song_facts.features_bytes(facts.arrays)
    with np.load(io.BytesIO(stored)) as data:
        assert "tone_low_bars" in data.files and "tone_high_bars" in data.files


# --- the correction -----------------------------------------------------------------------------


def test_the_correction_moves_b_half_way_cuts_first_and_boosts_only_with_headroom():
    assert tone_match.correction(4.0, 10.0, 5.0) == pytest.approx(-3.0)
    assert tone_match.correction(-18.0, -13.0, 5.0) == pytest.approx(-2.5)
    assert tone_match.correction(0.0, 20.0, 5.0) == pytest.approx(tone_match.MOST_CUT_DB)
    assert tone_match.correction(10.0, 0.0, 5.0) == pytest.approx(tone_match.MOST_BOOST_DB)
    assert tone_match.correction(10.0, 0.0, 0.6) == pytest.approx(0.6)
    assert tone_match.correction(10.0, 0.0, -2.0) == 0.0
    assert tone_match.correction(0.0, 0.4, 5.0) == 0.0  # 0.2 dB is not worth drawing


def test_the_ease_holds_the_gain_then_returns_to_exactly_one_evenly_in_db():
    curve = tone_match.eased(-3.0, 10.0, 16.0)
    times = np.linspace(0.0, 20.0, 401)
    values = np.interp(times, curve.times, curve.values)
    assert values[times <= 10.0] == pytest.approx(10 ** (-3 / 20))
    assert values[times >= 16.0] == pytest.approx(1.0)
    assert curve.values[-1] == 1.0 and curve.times[-1] == 16.0
    db = 20 * np.log10(np.interp(curve.times, curve.times, curve.values))
    assert np.all(np.diff(db) > 0)
    assert np.diff(db) == pytest.approx(np.full(db.size - 1, 3.0 / (db.size - 1)), abs=1e-9)


# --- the pass -----------------------------------------------------------------------------------


def _cue(song: SongInfo, bar: int) -> Cue:
    return Cue(bar, song.bar_time(bar), "phrase", 0.9, 4)


def _pair(a_tone=(4.0, -18.0), b_tone=(10.0, -13.0)):
    # loudness matched 1 dB down, peaks 4 dB under full scale: room for a 1.5 dB boost
    a = _toned(replace(_song(1, 1), lufs=-13.0, peak_db=-3.0), *a_tone)
    b = _toned(replace(_song(2, 2), lufs=-13.0, peak_db=-3.0), *b_tone)
    script = bass_swap_blend(a, b, _cue(a, 20), _cue(b, 4), bars=8)
    assert script is not None
    return script, a, b


def _at(curve: Curve, time: float) -> float:
    return float(np.interp(time, curve.times, curve.values))


def test_b_is_eased_toward_a_through_the_overlap_and_back_before_the_clip_ends():
    script, a, b = _pair()
    matched = tone_match.apply(script, a, b)
    assert matched.meta[tone_match.META_KEY] == {"low_db": -3.0, "high_db": -2.5}
    start, end = script.overlap
    back = script.duration - b.period
    bar = b.period * b.beats_per_bar
    for band, db in (("low", -3.0), ("high", -2.5)):
        before, after = getattr(script.b, band), getattr(matched.b, band)
        # multiplied, never replaced: the recipe's own shape is still there (where the recipe
        # has B's band down to nothing, as the bass swap does before the swap, it stays so)
        held = back - abs(db) / tone_match.EASE_DB_PER_BAR * bar
        for time in np.linspace(start, end, 33):
            if _at(before, time) < 1e-9:
                assert _at(after, time) == pytest.approx(0.0, abs=1e-9)
            elif time <= held:
                ratio = _at(after, time) / _at(before, time)
                assert 20 * np.log10(ratio) == pytest.approx(db, abs=1e-6), (band, time)
        for time in (back, back + 0.01, script.duration):
            assert _at(after, time) == pytest.approx(_at(before, time), abs=1e-9), (band, time)
        # exactly the recipe's curve times the ease (back at half a dB a bar, from where the
        # clip has room for it), at every point either names
        ease = tone_match.eased(db, max(start, min(end, held)), back)
        for time in after.times:
            assert _at(after, time) == pytest.approx(_at(before, time) * _at(ease, time), abs=1e-9)
        assert set(ease.times.tolist()) <= set(after.times.tolist())
        steps = np.diff(20 * np.log10(ease.values)) / (np.diff(ease.times) / bar)
        assert steps.max() <= tone_match.EASE_DB_PER_BAR + 1e-9
    # A, its mid band, and the timing are untouched
    assert matched.a is script.a
    assert matched.b.mid is script.b.mid and matched.overlap == script.overlap
    assert matched.duration == script.duration


def test_the_pass_leaves_alone_what_it_cannot_judge_or_need_not_touch():
    script, a, b = _pair()
    plain_a, plain_b = _song(1, 1), _song(2, 2)
    assert tone_match.apply(script, plain_a, plain_b) is script  # no tone facts
    assert tone_match.apply(script, a, a) is script  # already alike
    cut = replace(script, overlap=(script.overlap[0], script.overlap[0]))
    assert tone_match.apply(cut, a, b) is cut
    layered = replace(script, b=replace(script.b, stem="drums"))
    assert tone_match.apply(layered, a, b) is layered


def test_a_boost_is_given_only_with_the_headroom_for_it():
    script, a, b = _pair(a_tone=(4.0, -10.0), b_tone=(4.0, -16.0))
    matched = tone_match.apply(script, a, b)
    assert matched.meta[tone_match.META_KEY] == {"low_db": 0.0, "high_db": 1.5}
    assert matched.b.low is script.b.low
    # a quiet song brought up until its peaks reach the ceiling: no room for a boost
    loud = replace(b, lufs=-20.0, peak_db=-0.3)
    assert tone_match.apply(script, a, loud) is script


def test_a_short_clip_gets_a_smaller_correction():
    script, a, b = _pair()
    bar = b.period * b.beats_per_bar
    # two bars from the overlap's start to one beat before the end: at most 1 dB
    short = replace(script, duration=script.overlap[0] + 2 * bar + b.period)
    matched = tone_match.apply(short, a, b)
    assert matched.meta[tone_match.META_KEY] == {"low_db": -1.0, "high_db": -1.0}
    none = replace(script, duration=script.overlap[0] + b.period)
    assert tone_match.apply(none, a, b) is none


def test_a_layer_that_follows_b_is_matched_with_it():
    script, a, b = _pair()
    follower = replace(script.b, follows_b=True)
    other = replace(script.a)
    matched = tone_match.apply(replace(script, extras=[follower, other]), a, b)
    assert matched.extras[0].low.values.tolist() == matched.b.low.values.tolist()
    assert matched.extras[1] is other


def test_finish_runs_the_pass_only_with_its_flag_on():
    script, a, b = _pair()
    with flags.bound({"render.tone_match": False}):
        plain = finish(script, a, b)
    assert tone_match.META_KEY not in plain.meta
    with flags.bound({"render.tone_match": True}):
        matched = finish(script, a, b)
    assert matched.meta[tone_match.META_KEY] == {"low_db": -3.0, "high_db": -2.5}


# --- the match's variations (`vary.tone_match`) ------------------------------------------------


def test_a_varied_tone_match_moves_b_more_or_less_of_the_way(monkeypatch):
    from selecta.planner_core import variations

    script, a, b = _pair()
    with flags.bound({"render.tone_match": True, "vary.tone_match": False}):
        today = tone_match.apply(script, a, b)
    shares = {}
    for pick_at in range(3):
        monkeypatch.setattr(
            variations, "pick", lambda choices, k=pick_at: choices[min(k, len(choices) - 1)]
        )
        with flags.bound({"render.tone_match": True, "vary.tone_match": True}):
            made = tone_match.apply(script, a, b)
        shares[pick_at] = made.meta[tone_match.META_KEY]
        assert made.meta[variations.META_KEY]["tone_match"]["share"] in {0.35, 0.5, 0.65}
    assert shares[0] == today.meta[tone_match.META_KEY]
    assert abs(shares[1]["high_db"]) < abs(shares[0]["high_db"]) < abs(shares[2]["high_db"])
