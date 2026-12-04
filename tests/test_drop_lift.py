"""The drop lift (`planner.drop_lift`, planner_core/drop_lift.py) and the clip limiter acting only
where a clip mixes (audit C12, render/limit_span.py). Synthetic facts and arrays only: nothing is
read from disk and no song is rendered."""

from __future__ import annotations

import inspect
import json

import numpy as np
import pytest

from selecta import flags
from selecta.analysis.song import CLIP_CEILING_DB, Cue, SongInfo
from selecta.config import SAMPLE_RATE
from selecta.planner_core import drop_lift, techniques
from selecta.planner_core.finish import finish, in_mix
from selecta.planner_core.recipes.blend import bass_swap_blend
from selecta.planner_core.recipes.exits import cut_on_one
from selecta.render import dsp, limit_span, script_json

LIFT_ON = {"planner.drop_lift": True, "planner.move_shaping": False}


def _song(
    song_id: int,
    *,
    drop: int | None = None,
    bars: int = 40,
    lufs: float = -15.5,
    peak: float = -6.0,
    sub: float | None = None,
) -> SongInfo:
    period = 60.0 / 124.0
    beats = 0.3 + np.arange(bars * 4) * period
    energy, low = np.full(bars, 0.4), np.full(bars, 0.25)
    sections = [{"start_bar": 0, "end_bar": bars, "label": "verse"}]
    if drop is not None:
        energy[drop:], low[drop:] = 0.7, 0.4
        sections = [
            {"start_bar": 0, "end_bar": drop, "label": "intro"},
            {"start_bar": drop, "end_bar": bars, "label": "chorus"},
        ]
    return SongInfo(
        id=song_id,
        path=f"synthetic/{song_id}.wav",
        artist="Synthetic",
        title=str(song_id),
        genre=None,
        family="dance",
        duration=float(beats[-1] + period),
        bpm=124.0,
        beats=beats,
        bar_starts=np.arange(0, bars * 4, 4),
        beats_per_bar=4,
        constant_tempo=True,
        grid_confidence=1.0,
        sections=sections,
        camelot="8A",
        key_confidence=0.5,
        lufs=lufs,
        peak_db=peak,
        energy=0.5,
        energy_bars=energy,
        low_share_bars=low,
        sub_bass_bars=None if sub is None else np.full(bars, sub, dtype=np.float32),
    )


def _cue(song: SongInfo, bar: int) -> Cue:
    return Cue(bar, song.bar_time(bar), "phrase", 0.9, 4)


def _blend(a: SongInfo, b: SongInfo):
    """A 16-bar blend whose overlap ends on B's bar 16."""
    return bass_swap_blend(a, b, _cue(a, 24), _cue(b, 0), bars=16)


def _at(curve, time: float) -> float:
    return float(np.interp(time, curve.times, curve.values))


# --- headroom -------------------------------------------------------------------------------------


def test_headroom_is_the_ceiling_less_the_peak_at_the_playing_gain():
    loud = _song(1, lufs=-8.0, peak=-0.1)  # turned down 6 dB to the target
    assert loud.gain_db == pytest.approx(-6.0)
    assert loud.headroom_db == pytest.approx(-1.1 - (-0.1 - 6.0))
    held = _song(2, lufs=-20.0, peak=-3.0)  # raised only to its own peak, -1 dBFS
    assert held.headroom_db == pytest.approx(-0.1)


def test_the_headroom_ceiling_is_the_clip_limiters():
    assert inspect.signature(dsp.limit).parameters["ceiling_db"].default == CLIP_CEILING_DB


def test_the_lift_is_two_db_at_most_a_db_under_the_headroom_and_never_too_small_to_hear():
    assert drop_lift.lift_db(_song(1, lufs=-8.0, peak=-0.1), 16) == pytest.approx(2.0)
    near = _song(2, lufs=-15.0, peak=-4.0)  # gain 1: peak -3, headroom 1.9
    assert drop_lift.lift_db(near, 16) == pytest.approx(0.9)
    assert drop_lift.lift_db(_song(3, lufs=-20.0, peak=-3.0), 16) == 0.0
    assert drop_lift.lift_db(_song(4, lufs=-8.0, peak=-0.1, sub=0.7), 16) == 0.0


# --- the kill-slam --------------------------------------------------------------------------------


def test_a_blend_onto_b_drop_kills_the_low_end_and_slams_it_back_lifted_on_the_one():
    a, b = _song(1), _song(2, drop=16)
    with flags.bound(LIFT_ON):
        made = _blend(a, b)
        script = finish(made, a, b)
    at, kill = script.meta["drop_lift"]["drop"], script.meta["drop_lift"]["kill"]
    beat = 60.0 / 124.0
    assert at == pytest.approx(script.overlap[1], abs=1e-3)
    # a 16-bar intro ends on the drop: a 2-bar kill
    assert at - kill == pytest.approx(8 * beat, abs=1e-3)
    assert script.meta["techniques"] == [drop_lift.DROP, techniques.KILL_SLAM]
    low = script.b.low
    assert _at(low, kill + 0.1) == 0.0 and _at(low, at - drop_lift.SLAM_RAMP - 1e-4) == 0.0
    assert _at(low, at + 0.01) == pytest.approx(10 ** (2.0 / 20))
    # eased back to exactly 1.0 a beat before the clip ends, and held there
    assert _at(low, script.duration - beat) == 1.0
    assert low.values[-1] == 1.0 and low.times[-1] <= script.duration - beat + 1e-9
    # before the kill, B's own bass swap is untouched
    assert _at(low, kill - 1.0) == _at(made.b.low, kill - 1.0)


def test_with_the_flag_off_the_script_is_the_recipes():
    a, b = _song(1), _song(2, drop=16)
    with flags.bound({"planner.drop_lift": False, "planner.move_shaping": False}):
        script = finish(_blend(a, b), a, b)
    assert "techniques" not in script.meta and "drop_lift" not in script.meta


def test_no_drop_in_the_clip_leaves_the_script_alone():
    a, b = _song(1), _song(2, drop=30)
    with flags.bound({"planner.move_shaping": False}):
        made = _blend(a, b)
    assert drop_lift.apply(made, a, b) is made


def test_a_cut_into_b_drop_kills_a_on_a_own_beat():
    a, b = _song(1), _song(2, drop=16)
    with flags.bound(LIFT_ON):
        script = finish(cut_on_one(a, b, _cue(a, 24), _cue(b, 16)), a, b)
    settings = script.meta["drop_lift"]
    # two bars would start the clip killed: one bar, on A's bar line
    assert settings["drop"] - settings["kill"] == pytest.approx(4 * 60.0 / 124.0, abs=1e-3)
    assert _at(script.a.low, settings["kill"] + 0.05) == 0.0
    assert _at(script.a.low, settings["kill"] - drop_lift.KILL_RAMP - 0.01) == 1.0


def test_no_lift_without_headroom_but_still_the_slam():
    a, b = _song(1), _song(2, drop=16, lufs=-20.0, peak=-3.0)
    with flags.bound(LIFT_ON):
        script = finish(_blend(a, b), a, b)
    assert script.meta["drop_lift"]["lift_db"] == 0.0
    assert float(np.max(script.b.low.values)) == 1.0
    assert techniques.KILL_SLAM in script.meta["techniques"]


def test_b_holding_its_bass_out_on_its_drop_gets_no_slam():
    a, b = _song(1), _song(2, drop=4)
    with flags.bound(LIFT_ON):
        # B's drop lands where the blend still has B's bass cut
        script = finish(bass_swap_blend(a, b, _cue(a, 24), _cue(b, 0), bars=16), a, b)
    assert script.meta.get("techniques") == [drop_lift.DROP]


# --- spacing --------------------------------------------------------------------------------------


def test_a_kill_slam_keeps_its_distance_but_the_drop_is_still_counted():
    a, b = _song(1), _song(2, drop=16)
    earlier = techniques.Played(("bass_swap_blend", drop_lift.DROP, techniques.KILL_SLAM))
    with flags.bound(LIFT_ON), in_mix([earlier, "cut_on_one"]):
        script = finish(_blend(a, b), a, b)
    assert script.meta["techniques"] == [drop_lift.DROP]
    assert "drop_lift" not in script.meta


def test_at_most_one_drop_in_four():
    slam = techniques.Played(("bass_swap_blend", drop_lift.DROP, techniques.KILL_SLAM), at=0.0)
    drop = techniques.Played(("bass_swap_blend", drop_lift.DROP))
    plain = techniques.Played(("bass_swap_blend",))
    # far enough back for the ledger and the moments clock, but only two drops since
    recent = [slam, *[plain] * 8, drop, drop]
    with flags.bound({"planner.moments": False}):
        assert not drop_lift.spaced(recent, now=3600.0)
        assert drop_lift.spaced([*recent, drop], now=3600.0)


def test_with_moments_on_a_kill_slam_is_a_moment_twenty_minutes_apart():
    slam = techniques.Played(("bass_swap_blend", drop_lift.DROP, techniques.KILL_SLAM), at=0.0)
    drop = techniques.Played(("bass_swap_blend", drop_lift.DROP))
    recent = [slam, *[drop] * 7]
    with flags.bound({"planner.moments": True}):
        assert not drop_lift.spaced(recent, now=15 * 60.0)
        assert drop_lift.spaced(recent, now=25 * 60.0)
    with flags.bound({"planner.moments": False}):
        assert drop_lift.spaced(recent, now=15 * 60.0)


# --- the clip limiter acts only where the clip mixes (C12) ----------------------------------------


def _part(song, start, duration, gain, out0=0.0, **extra):
    part = {
        "source": {"song": song, "role": "mix"},
        "window_origin": 0,
        "facts": {"gain_db": -3},
        "warp": {"output": [out0, out0 + duration], "source": [start, start + duration]},
        "gain": gain,
        "low": [[0, 1]],
        "mid": [[0, 1]],
        "high": [[0, 1]],
        "highpass": None,
        "lowpass": None,
        "echo": None,
        "echo_send": None,
        "wash": None,
        "wash_send": None,
        "render_from": None,
        "render_until": None,
        "follows_b": False,
    }
    part.update(extra)
    return part


def _script(**fields):
    base = {
        "schema": 1,
        "facts_version": 1,
        "expects_beats_aligned": False,
        "quiet_allowed": 0,
        "extras": [],
        "meta": {},
    }
    return script_json.from_json(json.dumps({**base, **fields}))


BLEND = {
    "style": "bass_swap_blend",
    "duration": 10,
    "overlap": [2, 6],
    "a": _part(1, 30, 6.05, [[2, 1], [6, 0]]),
    "b": _part(2, 0, 8.05, [[1.95, 0], [2, 0], [4, 1]], out0=1.95),
}
ECHO = {
    "style": "echo_out",
    "duration": 14,
    "overlap": [6, 6.02],
    "a": _part(
        1,
        30,
        6.05,
        [[5.995, 1], [6.02, 0]],
        echo={
            "delay_seconds": 0.5,
            "feedback": 0.6,
            "wet": 0.35,
            "return_highpass_hz": 250,
            "damp_lowpass_hz": 6000,
        },
        echo_send=[[4.98, 0], [5, 1], [6, 1], [6.02, 0]],
    ),
    "b": _part(2, 0, 8, [[6, 0], [6.02, 1]], out0=6),
}


def test_the_span_is_where_two_songs_sound_and_the_tails_ring():
    # the same numbers web/src/dsp/render/limitSpan.test.ts reads from the same scripts
    assert limit_span.span(_script(**BLEND)) == pytest.approx((1.9, 6.1))
    # seven repeats of a 0.5 s echo above 1%, after a send that ends at 6.02
    assert limit_span.span(_script(**ECHO)) == pytest.approx((4.93, 9.57))


def test_the_limiter_leaves_the_clip_ends_as_they_are_and_holds_the_mix_to_the_ceiling():
    count = 6 * SAMPLE_RATE
    t = np.arange(count) / SAMPLE_RATE
    tone = (0.97 * np.sin(2 * np.pi * 997.0 * t)).astype(np.float32)
    audio = np.stack([tone, tone], axis=1)  # over the ceiling everywhere
    span = (2 * SAMPLE_RATE, 4 * SAMPLE_RATE)
    edge = limit_span.join_samples()
    out = dsp.limit(audio, span=span, edge=edge)
    hold = limit_span.hold_samples()
    assert np.array_equal(out[: span[0] - hold], audio[: span[0] - hold])
    assert np.array_equal(out[span[1] + hold :], audio[span[1] + hold :])
    ceiling = 10 ** (CLIP_CEILING_DB / 20)
    assert float(np.max(dsp.true_peaks(out)[span[0] : span[1]])) <= ceiling * 1.001
    # a span reaching the clip's ends: still exactly the song on each join
    whole = dsp.limit(audio, span=(0, count), edge=edge)
    assert np.array_equal(whole[:edge], audio[:edge])
    assert np.array_equal(whole[-edge:], audio[-edge:])
    middle = slice(edge + hold, count - edge - hold)
    assert float(np.max(dsp.true_peaks(whole)[middle])) <= ceiling * 1.001
    # without a span it is the limiter it always was: the whole clip held down
    assert float(np.max(dsp.true_peaks(dsp.limit(audio))[hold:-hold])) <= ceiling * 1.001


def test_the_audit_reads_the_true_peak_only_where_the_limiter_governs():
    script = _script(**BLEND)
    count = int(round(script.duration * SAMPLE_RATE))
    first, last = limit_span.governed(script, count)
    assert (first, last) == limit_span.samples(script, count)  # far from the edges
    assert limit_span.governed(_script(**{**BLEND, "overlap": [0, 10]}), count)[0] == (
        limit_span.join_samples() + limit_span.hold_samples()
    )


def test_the_entry_level_reads_a_before_a_kill_pulls_its_bass_out():
    from selecta.audit import checks
    from selecta.render.engine import Rendered

    times = np.arange(10 * SAMPLE_RATE) / SAMPLE_RATE
    level = np.where((times >= 4.5) & (times < 6.0), 0.1, 0.5).astype(np.float32)
    audio = np.stack([level, level], axis=1)
    cut = {**BLEND, "overlap": [6, 6]}
    plain = Rendered(_script(**cut), audio, audio, audio)
    lifted = {"drop_lift": {"drop": 6.0, "kill": 4.5, "lift_db": 0.0}}
    killed = Rendered(_script(**cut, meta=lifted), audio, audio, audio)
    assert not checks._entry_level(plain).passed
    assert checks._entry_level(killed).value == pytest.approx(0.0, abs=1e-6)
