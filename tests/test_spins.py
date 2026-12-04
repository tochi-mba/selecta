"""The backspin and the reverse swell (`move.backspin`, `move.reverse_reverb`;
planner_core/recipes/spins.py, render/dsp.py `backspin` and `reverse_swell`), and the vinyl brake's
settings in the seam's cache key (audit C14).

On synthetic songs and hand-made audio, so every test is quick. The browser's twins are checked
sample for sample by the device-render goldens (tools/golden_cases/spins.py).
"""

from __future__ import annotations

import dataclasses

import numpy as np
import pytest
from brain_helpers import song_info

from selecta import flags
from selecta.analysis.song import Cue
from selecta.config import SAMPLE_RATE
from selecta.planner_core.recipes import all_recipes
from selecta.planner_core.recipes.exits import vinyl_brake
from selecta.planner_core.recipes.spins import (
    SPIN_BEATS_BACK,
    SPIN_GAP,
    SPIN_MOST_SECONDS_BACK,
    SPIN_TAIL_SHARE,
    SWELL_MOST_SECONDS,
    backspin,
    reverse_reverb,
)
from selecta.render import dsp, engine
from selecta.render.cache_key import canonical_script
from selecta.render.script import FX_KEY, REQUIRES_KEY, needs

SPINS = {"move.backspin": True, "move.reverse_reverb": True}


def _song(song_id: int, bpm: float = 120.0, family: str = "dance"):
    song = song_info(song_id, song_id + 2, title=f"song {song_id}", artist="test", bpm=bpm)
    return dataclasses.replace(song, family=family)


def _cue(song, bar: int) -> Cue:
    return Cue(bar, song.bar_time(bar), "phrase", 0.9, 4)


def _at(seconds: float) -> int:
    return int(round(seconds * SAMPLE_RATE))


def _value(curve, time: float) -> float:
    return float(np.interp(time, curve.times, curve.values))


def _rms(signal: np.ndarray) -> float:
    return float(np.sqrt(np.mean(np.square(signal, dtype=np.float64))))


# --- the recipes ---------------------------------------------------------------------------------


def test_each_spin_is_offered_only_with_its_flag():
    with flags.bound({"move.backspin": False, "move.reverse_reverb": False}):
        names = set(all_recipes())
    assert not names & {"backspin", "reverse_reverb"}
    with flags.bound(SPINS):
        names = set(all_recipes())
    assert {"backspin", "reverse_reverb"} <= names


def test_a_backspin_is_for_a_jump_in_tempo_or_a_change_of_genre():
    a = _song(1)
    near = _song(2, bpm=120.0 * (1 + SPIN_GAP / 2))
    assert backspin(a, near, _cue(a, 16), _cue(near, 4)) is None
    crossed = dataclasses.replace(near, family="hiphop")
    assert backspin(a, crossed, _cue(a, 16), _cue(crossed, 4)) is not None
    far = _song(3, bpm=120.0 * (1 + SPIN_GAP * 1.5))
    assert backspin(a, far, _cue(a, 16), _cue(far, 4)) is not None


def test_a_backspin_spins_a_back_on_its_last_beat_and_lands_b_on_the_next_one():
    a, b = _song(1), _song(2, bpm=140.0)
    script = backspin(a, b, _cue(a, 16), _cue(b, 4))
    spin = script.meta[FX_KEY]["backspin"]
    beat = a.period
    cut = script.meta["cut"]
    # the spin starts on beat 4 and its fading tail runs on under B's landing, so no gap opens
    assert cut - spin["start"] == pytest.approx(beat)
    assert spin["end"] == pytest.approx(cut + SPIN_TAIL_SHARE * beat)
    assert 0 < spin["back"] <= min(SPIN_BEATS_BACK * beat, SPIN_MOST_SECONDS_BACK)
    # A plays (spun) to the spin's end, then is gone; B plays from the landing
    assert _value(script.a.gain, cut + 0.01) == 1.0
    assert _value(script.a.gain, spin["end"] + 0.05) == 0.0
    assert _value(script.b.gain, cut) == pytest.approx(1.0, abs=0.05)
    assert script.meta[REQUIRES_KEY] == ["backspin"]
    assert needs(script) == frozenset({"backspin"}) and engine.lacking(script) == frozenset()


def _strong(song):
    """The song with every bar as full as its usual one (a synthetic song's intro is quiet)."""
    return dataclasses.replace(song, energy_bars=np.ones_like(song.energy_bars))


def test_a_reverse_swell_rises_into_b_landing_and_ends_on_it():
    a, b = _song(1), _strong(_song(2))
    script = reverse_reverb(a, b, _cue(a, 16), _cue(b, 4))
    swell = script.meta[FX_KEY]["reverse_reverb"]
    cut = script.meta["cut"]
    assert swell["at"] == pytest.approx(cut)
    rise = cut - script.meta["swell_from"]
    assert 0.5 < rise < SWELL_MOST_SECONDS <= 2.0
    room = dsp.room_response(swell["decay_seconds"], swell["damping"]).shape[0]
    assert rise == pytest.approx(room / SAMPLE_RATE)
    # A eases its mids and highs down under the swell; its lows stay
    assert _value(script.a.mid, cut) < 1.0 and _value(script.a.high, cut) < 1.0
    assert script.meta[REQUIRES_KEY] == ["reverse_reverb"]
    assert needs(script) == frozenset({"reverse_reverb"}) and engine.lacking(script) == frozenset()


def test_a_reverse_swell_needs_a_first_bar_with_something_in_it():
    a, b = _song(1), _strong(_song(2))
    entry = _cue(b, 4)
    assert reverse_reverb(a, b, _cue(a, 16), entry) is not None
    quiet = np.array(b.energy_bars, dtype=float)
    quiet[entry.bar] = 0.5
    assert reverse_reverb(a, dataclasses.replace(b, energy_bars=quiet), _cue(a, 16), entry) is None


# --- the sound ----------------------------------------------------------------------------------


def test_backspin_leaves_a_alone_before_and_silent_after():
    audio = np.full((_at(8), 2), 0.5, dtype=np.float32)
    audio[: _at(5)] = 0.0  # silence before 5 s, so only a read backwards goes quiet
    start, end, back = 6.0, 6.5, 2.0
    spun = dsp.backspin(audio, start, end, back)
    assert spun.shape == audio.shape and spun.dtype == np.float32
    np.testing.assert_array_equal(spun[: _at(start)], audio[: _at(start)])
    assert not spun[_at(end) :].any()
    assert np.isfinite(spun).all()
    span = _at(end) - _at(start)
    early = spun[_at(start) + int(0.04 * span) : _at(start) + int(0.12 * span), 0]
    late = spun[_at(start) + int(0.4 * span) : _at(start) + int(0.7 * span), 0]
    # early in the spin it is still over the music just before the spin; past half its distance
    # it reads the silence before 5 s
    assert _rms(early) > 0.1
    assert _rms(late) < 0.02
    # a spin with nowhere to go is no spin
    assert dsp.backspin(audio, 0.0, 0.5, 2.0) is audio


def test_reverse_swell_rises_out_of_silence_and_ends_exactly_on_the_landing():
    landing, beat, decay = 4.0, 0.5, 1.0
    audio = np.zeros((_at(8), 2), dtype=np.float32)
    times = np.arange(_at(8) - _at(landing)) / SAMPLE_RATE
    audio[_at(landing) :] = (0.4 * np.sin(2 * np.pi * 220 * times))[:, None]
    swell = dsp.reverse_swell(audio, landing, beat, decay, 0.45, 0.5, 400.0)
    room = dsp.room_response(decay, 0.45).shape[0]
    assert swell.shape == audio.shape
    assert not swell[: _at(landing) - room].any()
    assert not swell[_at(landing) :].any()
    tenth = room // 10
    first = swell[_at(landing) - room : _at(landing) - room + tenth]
    last = swell[_at(landing) - tenth : _at(landing)]
    assert _rms(last) > 4 * _rms(first)
    # its top, the last half beat, about 6 dB under the beat it was made from
    top = _rms(swell[_at(landing) - _at(beat / 2) : _at(landing)])
    hit = _rms(audio[_at(landing) : _at(landing + beat)])
    assert 0.3 < top / hit < 0.7
    silent = np.zeros_like(audio)
    assert not dsp.reverse_swell(silent, landing, beat, decay, 0.45, 0.5, 400.0).any()


# --- the vinyl brake in the cache key (audit C14) ------------------------------------------------


def test_the_vinyl_brake_says_where_it_runs_in_its_fx_which_the_cache_key_holds():
    a, b = _song(1), _song(2)
    script = vinyl_brake(a, b, _cue(a, 16), _cue(b, 4))
    brake = script.meta[FX_KEY]["vinyl_brake"]
    assert brake["end"] == pytest.approx(script.meta["cut"]) and brake["start"] < brake["end"]
    assert script.meta[REQUIRES_KEY] == ["vinyl_brake"]
    assert engine._brake(script) == (brake["start"], brake["end"])
    before = canonical_script(script)
    longer = dataclasses.replace(
        script,
        meta={**script.meta, FX_KEY: {"vinyl_brake": {**brake, "start": brake["start"] - 0.2}}},
    )
    assert canonical_script(longer) != before


def test_an_older_script_with_its_brake_outside_fx_still_brakes():
    a, b = _song(1), _song(2)
    script = vinyl_brake(a, b, _cue(a, 16), _cue(b, 4))
    brake = script.meta[FX_KEY]["vinyl_brake"]
    old = dataclasses.replace(
        script, meta={"cut": script.meta["cut"], "vinyl_brake": [brake["start"], brake["end"]]}
    )
    assert engine._brake(old) == (brake["start"], brake["end"])
    assert needs(old) == frozenset({"vinyl_brake"}) and engine.lacking(old) == frozenset()


def test_both_engines_list_the_spins_as_played():
    assert {"key_move", "vinyl_brake", "backspin", "reverse_reverb"} <= engine.PLAYS


def test_the_planner_cores_sample_rate_is_the_renderers():
    from selecta import config
    from selecta.planner_core.recipes import spins

    assert spins.SAMPLE_RATE == config.SAMPLE_RATE


# --- the variations' engine changes (`vary.backspin`, `vary.vinyl_brake`) ------------------------


def test_a_dragged_spin_plays_on_forwards_slowing_to_a_stop_then_is_thrown_back():
    span, back = 2000, 900.0
    plain, plain_speed = dsp._spin_path(span, back)
    same, same_speed = dsp._spin_path(span, back, 0.0)
    np.testing.assert_array_equal(plain, same)
    np.testing.assert_array_equal(plain_speed, same_speed)
    distance, speed = dsp._spin_path(span, back, 0.3)
    split = int(np.floor(0.3 * span))
    # forwards first (a negative distance back), slowing evenly from real speed to nothing
    assert np.all(distance[:split] <= 0.0) and np.all(np.diff(distance[:split]) < 0.0)
    assert speed[0] == 1.0 and speed[split - 1] < 0.01
    assert distance[split - 1] == pytest.approx(-split / 2.0, abs=1.0)
    # then thrown back from where it stopped, `back` samples, as fast as a spin is
    assert distance[-1] == pytest.approx(back - split / 2.0)
    assert speed[split:].max() > 1.0
    # a drag never takes more than half the spin
    capped, _ = dsp._spin_path(span, back, 0.9)
    assert capped[-1] == pytest.approx(back - int(span * dsp.BACKSPIN_MOST_DRAG) / 2.0)


def test_a_dragged_backspin_dips_where_the_hand_stops_the_record():
    audio = np.full((_at(8), 2), 0.5, dtype=np.float32)
    start, end, back = 6.0, 6.8, 2.0
    spun = dsp.backspin(audio, start, end, back, drag=0.3)
    np.testing.assert_array_equal(spun[: _at(start)], audio[: _at(start)])
    assert not spun[_at(end) :].any() and np.isfinite(spun).all()
    span = _at(end) - _at(start)
    stop = _at(start) + int(0.3 * span)
    playing = spun[_at(start) : _at(start) + int(0.05 * span), 0]
    stopped = spun[stop - int(0.01 * span) : stop, 0]  # the hand's last moment before the throw
    assert _rms(stopped) < 0.5 * _rms(playing)
    assert not np.array_equal(spun, dsp.backspin(audio, start, end, back))


def test_a_brake_stops_like_a_motor_unless_told_otherwise():
    audio = np.tile(np.arange(_at(4), dtype=np.float32)[:, None] / SAMPLE_RATE, (1, 2))
    start, end = 2.0, 3.0
    motor = dsp.vinyl_brake(audio, start, end)
    np.testing.assert_array_equal(motor, dsp.vinyl_brake(audio, start, end, power=2.0, floor=0.08))
    hand = dsp.vinyl_brake(audio, start, end, power=1.0, floor=0.04)
    slow = dsp.vinyl_brake(audio, start, end, power=3.0, floor=0.08)

    def speed(braked, share):
        index = _at(start) + int(share * (_at(end) - _at(start)))
        return float((braked[index + 1, 0] - braked[index - 1, 0]) * SAMPLE_RATE / 2.0)

    # each reads the audio at its own speed: the hand falls evenly to its floor, the slow motor
    # holds its speed longer, then falls late
    assert speed(hand, 0.5) == pytest.approx(1 - 0.96 * 0.5, abs=0.01)
    assert speed(hand, 0.999) == pytest.approx(0.04, abs=0.01)
    assert speed(motor, 0.5) == pytest.approx(1 - 0.92 * 0.25, abs=0.01)
    assert speed(slow, 0.5) > speed(motor, 0.5) > speed(hand, 0.5)


def test_an_engine_reads_a_spins_drag_and_a_brakes_curve_and_defaults_without_them():
    a, b = _song(1), _song(2)
    script = vinyl_brake(a, b, _cue(a, 16), _cue(b, 4))
    assert engine._brake_curve(script) == (dsp.BRAKE_POWER, dsp.BRAKE_FLOOR)
    brake = script.meta[FX_KEY]["vinyl_brake"]
    hand = {**brake, "power": 1.0, "floor": 0.04}
    curved = dataclasses.replace(script, meta={**script.meta, FX_KEY: {"vinyl_brake": hand}})
    assert engine._brake_curve(curved) == (1.0, 0.04)
    assert {"spin_drag", "brake_curve"} <= engine.PLAYS
