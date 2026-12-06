"""T0010: deterministic, original fixture audio for analysis and render tests.

Everything here is synthesised from `synth.make_track` with fixed seeds, so it is the same on every
machine and contains no real or licensed music. It holds:

- a steady track whose beat grid is known exactly (`steady`),
- named beat grids that a tracker can get wrong (`INVALID_GRIDS`),
- cue positions that sit on the known bars, and one that does not (`cue_bars`, `off_grid_time`),
- a pair whose requested blend cannot work, so the renderer has to fall back (`fallback_pair`);
- songs the planner was never tuned on (T-20261125-f6ce): no beat (`beatless`), three or six to
  the bar (`in_metre`), and long silence at either end (`padded`).
"""

from __future__ import annotations

from collections.abc import Callable

import numpy as np
from synth import SR, SynthTrack, _hat, _kick, _mix_in, _snare, make_track


def steady(bpm: float = 120.0, bars: int = 48, seed: int = 1) -> SynthTrack:
    """A four-on-the-floor loop whose beats and downbeats are exactly known."""
    return make_track(bpm=bpm, bars=bars, seed=seed)


def drifting(bpm: float = 100.0, seed: int = 3) -> SynthTrack:
    """A valid but wandering grid, as a live drummer would play it."""
    return make_track(bpm=bpm, drift=0.03, seed=seed)


def _too_few(track: SynthTrack) -> np.ndarray:
    return track.beats[:8]


def _empty(track: SynthTrack) -> np.ndarray:
    return np.asarray([], dtype=np.float64)


def _spurious(track: SynthTrack) -> np.ndarray:
    """An extra off-beat hit after every bar's first beat, as a tracker fooled by the hat does."""
    extra = track.downbeats + (track.beats[1] - track.beats[0]) * 0.3
    return np.sort(np.concatenate((track.beats, extra)))


def _gappy(track: SynthTrack) -> np.ndarray:
    """Whole beats missing, as when a tracker loses a quiet break."""
    return np.delete(track.beats, [10, 11, 30, 31, 32])


INVALID_GRIDS: dict[str, Callable[[SynthTrack], np.ndarray]] = {
    "too_few": _too_few,
    "empty": _empty,
    "spurious": _spurious,
    "gappy": _gappy,
}


def cue_bars(track: SynthTrack) -> dict[str, float]:
    """Mix-in, mid and mix-out cue times, each on a known downbeat."""
    bars = track.downbeats
    return {
        "mix_in": float(bars[0]),
        "middle": float(bars[bars.size // 2]),
        "mix_out": float(bars[-8]),
    }


def off_grid_time(track: SynthTrack) -> float:
    """A time halfway between two beats, which no cue should ever snap to."""
    return float((track.beats[20] + track.beats[21]) / 2)


def fallback_pair() -> tuple[SynthTrack, SynthTrack]:
    """120 and 85 BPM: too far apart for a beat-matched blend, so a seam must fall back."""
    return make_track(bpm=120, bars=48, seed=1), make_track(bpm=85, bars=48, seed=2)


def in_metre(beats_per_bar: int, bpm: float, bars: int, seed: int = 5) -> SynthTrack:
    """A loop with `beats_per_bar` beats to the bar: a kick on each bar's first beat, lighter ones
    after. With six to the bar it is 6/8: `bpm` counts eighths, and the track's beats and downbeats
    are what a tracker hears there, the dotted quarter, two to the bar."""
    rng = np.random.default_rng(seed)
    period = 60.0 / bpm
    beats = 0.5 + np.arange(bars * beats_per_bar) * period
    mono = np.zeros(int((beats[-1] + period + 1.0) * SR))
    kick, snare, hat = _kick(), _snare(rng), _hat(rng)
    compound = beats_per_bar == 6
    for i, beat in enumerate(beats):
        step = i % beats_per_bar
        _mix_in(mono, kick, beat, 0.9 if step == 0 else 0.0 if compound else 0.4)
        if step and (step == 3 or not compound):
            _mix_in(mono, snare, beat, 0.35)
        _mix_in(mono, hat, beat, 0.25)
        if step == 0:
            t = np.arange(int(period * beats_per_bar * SR)) / SR
            swell = np.minimum(1.0, t * 40) * np.exp(-t * 0.8)
            _mix_in(mono, np.sin(2 * np.pi * 55 * t) * swell * 0.35, beat, 1.0)
    mono *= 0.8 / max(float(np.max(np.abs(mono))), 1e-6)
    stereo = np.stack((mono, mono), axis=1).astype(np.float32)
    if compound:
        return SynthTrack(stereo, bpm / 3, beats[::3], beats[::beats_per_bar], 55.0)
    return SynthTrack(stereo, bpm, beats, beats[::beats_per_bar], 55.0)


def beatless(seconds: float = 60.0, seed: int = 9) -> SynthTrack:
    """An ambient pad with a spoken-like murmur over it and no beat at all: a tracker hears none."""
    t = np.arange(int(seconds * SR)) / SR
    pad = sum(np.sin(2 * np.pi * f * t) for f in (110.0, 138.6, 164.8)) * 0.1
    swell = 0.6 + 0.4 * np.sin(2 * np.pi * t / 17.0)
    talking = np.sin(2 * np.pi * 3.1 * t) > 0.3
    murmur = np.random.default_rng(seed).normal(size=t.size) * 0.05 * talking
    mono = (pad * swell + murmur).astype(np.float32)
    empty = np.asarray([], dtype=np.float64)
    return SynthTrack(np.stack((mono, mono), axis=1), 0.0, empty, empty, 110.0)


def padded(track: SynthTrack, seconds: float = 12.0) -> SynthTrack:
    """`track` with `seconds` of silence before and after it, its beats moved to match."""
    quiet = np.zeros((int(round(seconds * SR)), track.audio.shape[1]), dtype=np.float32)
    shift = quiet.shape[0] / SR
    audio = np.concatenate((quiet, track.audio, quiet))
    return SynthTrack(audio, track.bpm, track.beats + shift, track.downbeats + shift, track.root_hz)
