"""Kick-keyed low duck (`render.low_duck`), the last finishing pass (`finish`).

The plan (docs/research/dj-craft-2.md, "Low-end ducking"): where both songs' low ends sound
together, A's band below 200 Hz dips on each of B's kicks, so two basses and two kicks don't pile
up in one band. No DJ mixer ships this; production practice gives the numbers: a dip of 2 to 4 dB
(3.5 here, never over 6), attack under 10 ms, a short hold and a quick release (a sixteenth note),
since a deeper dip or a release of a quarter note reads as pumping.

The pass finds the stretch where both songs' low ends are up (`shared_lows`: each part's low curve
times its fader, with a highpass above 120 Hz counting as no low end), predicts B's kicks there from
its beats and drum pattern (`kicks`: the low-band steps of `pattern_bars` that stand out), and sets
`Part.low_duck` on A (`render.script.LowDuck`): the depth eases in and out over a bar of B (half the
stretch when it is shorter), with B's downbeat to trade the low end on outright if the engine finds
the two songs' kicks more than 2 ms apart (`render.duck`). The kicks and the downbeat are named in
seconds of song B, so a take that moves B moves them too. The script then lists "low_duck" in
`meta["requires"]` (`render.script.require`) and in `meta["techniques"]`.

A duck needs room to work: today's bass swaps trade the low end across about one beat, where only
one kick falls. With the duck on, shaping (`shaping.shape_for`) widens the swap to a bar for an
8-bar overlap and two bars for 16 or more (`swap_beats`), so the bars both low ends share stay
about an eighth of the overlap (the low-clash audit allows 15%). A stretch shorter than two of B's
beats, or with fewer than two predicted kicks, keeps the script as the recipe made it.
"""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

import numpy as np

from selecta.analysis.song import Cue, SongInfo
from selecta.planner_core.fit import fold_ratio
from selecta.planner_core.techniques import META_KEY
from selecta.render.script import LowDuck, Part, TransitionScript, require

if TYPE_CHECKING:
    from selecta.planner_core.variations import Variation

DEPTH_DB = 3.5
"""How far A's low band dips under a kick (research: 2 to 4 dB)."""
PATTERN_STEPS = 16
"""Steps per bar in each band of `pattern_bars` (low band first)."""
KICK_STEP = 0.5
"""A low-band step at least this strong (each bar's strongest step is 1) that stands above its
neighbours is a kick."""
KICKS_PER_BAR = 2
"""A bar with fewer predicted kicks than this has no kick pattern to duck under."""
KICK_BARS_SHARE = 0.75
"""Share of B's overlap bars that must have a kick pattern before a swap is widened for the duck."""
SHARED_FLOOR = 1e-3
"""A low end quieter than -60 dB is not sounding."""
HIGHPASS_CUTS_LOWS_HZ = 120.0
"""A highpass at or above this has taken a kick's body away."""
WIDEN_FROM_BARS = 8
"""Overlaps shorter than this keep their swap: a widened one would share too much of them."""


def _peaks(row: np.ndarray) -> np.ndarray:
    """The steps of one bar's low band that are kicks: at least `KICK_STEP` and the peak among
    their neighbours (a plateau of equal steps is one kick, at its first step)."""
    before = np.concatenate(([0.0], row[:-1]))
    after = np.concatenate((row[1:], [0.0]))
    return (row >= KICK_STEP) & (row > before) & (row >= after)


def kicks(song: SongInfo, start: float, end: float) -> list[float]:
    """The song's predicted kicks between `start` and `end` (seconds of the song), each at its
    step's place in its bar. Empty without a drum pattern: no kick is guessed."""
    pattern = song.pattern_bars
    bar_times = song.bar_times
    if pattern is None or pattern.size == 0 or bar_times.size == 0:
        return []
    bar_seconds = song.period * song.beats_per_bar
    found: list[float] = []
    for bar in range(song.bar_at(start), min(song.bar_at(end) + 1, pattern.shape[0])):
        first = float(bar_times[bar])
        last = float(bar_times[bar + 1]) if bar + 1 < bar_times.size else first + bar_seconds
        step = (last - first) / PATTERN_STEPS
        for k in np.flatnonzero(_peaks(pattern[bar, :PATTERN_STEPS].astype(np.float64))):
            time = first + int(k) * step
            if start <= time <= end:
                found.append(time)
    return found


def kicks_through(a: SongInfo, b: SongInfo, entry_bar: int, bars: int) -> bool:
    """Does B keep a kick pattern through the overlap (B's bars from `entry_bar`, as many as the
    overlap's `bars` cover at B's pulse)?"""
    pattern = b.pattern_bars
    if pattern is None or pattern.size == 0:
        return False
    count = max(int(round(bars * fold_ratio(a, b))), 1)
    first = max(entry_bar, 0)
    rows = pattern[first : first + count, :PATTERN_STEPS].astype(np.float64)
    if rows.shape[0] < count:
        return False
    steady = sum(int(np.count_nonzero(_peaks(row)) >= KICKS_PER_BAR) for row in rows)
    return steady >= KICK_BARS_SHARE * count


def swap_beats(a: SongInfo, b: SongInfo, entry_cue: Cue, bars: int, beats: float) -> float:
    """How many beats a bass swap of `beats` trades over with the duck on: a bar for an overlap of
    8 bars, two for 16 or more, never shorter than it was. An overlap shorter than 8 bars, or a B
    without a steady kick pattern to duck under, keeps its swap."""
    if bars < WIDEN_FROM_BARS or not kicks_through(a, b, entry_cue.bar, bars):
        return beats
    per_bar = max(int(a.beats_per_bar), 1)
    return max(beats, float(per_bar * (2 if bars >= 2 * WIDEN_FROM_BARS else 1)))


def _low_level(part: Part, time: float) -> float:
    """How much of the part's low end sounds at `time`: its low curve times its fader, nothing once
    a highpass has passed `HIGHPASS_CUTS_LOWS_HZ`."""
    if part.highpass is not None:
        cutoff = float(np.interp(time, part.highpass.times, part.highpass.values))
        if cutoff >= HIGHPASS_CUTS_LOWS_HZ:
            return 0.0
    low = float(np.interp(time, part.low.times, part.low.values))
    gain = float(np.interp(time, part.gain.times, part.gain.values))
    return low * gain


def shared_lows(script: TransitionScript) -> tuple[float, float] | None:
    """The longest stretch of the overlap where both songs' low ends sound, or None. The curves are
    straight between their points, so each piece between two points is judged at its middle."""
    first, last = script.overlap
    if last <= first:
        return None
    curves = [script.a.low, script.a.gain, script.b.low, script.b.gain]
    curves += [part.highpass for part in (script.a, script.b) if part.highpass is not None]
    knots = np.unique(np.concatenate([[first, last], *[curve.times for curve in curves]]))
    knots = knots[(knots >= first) & (knots <= last)].tolist()
    best: tuple[float, float] | None = None
    run: float | None = None
    for left, right in zip(knots[:-1], knots[1:], strict=True):
        middle = (left + right) / 2.0
        both = (
            _low_level(script.a, middle) > SHARED_FLOOR
            and _low_level(script.b, middle) > SHARED_FLOOR
        )
        if both and run is None:
            run = left
        elif not both and run is not None:
            if best is None or left - run > best[1] - best[0]:
                best = (run, left)
            run = None
    if run is not None and (best is None or knots[-1] - run > best[1] - best[0]):
        best = (run, knots[-1])
    return best


def _swap_source(script: TransitionScript, b: SongInfo, start: float, end: float) -> float:
    """B's downbeat (seconds of song B) to trade the low end on: the recipe's swap when it falls in
    the stretch, else B's bar line nearest the stretch's middle."""
    swap = script.meta.get("swap")
    if isinstance(swap, (int, float)) and start < float(swap) < end:
        return float(script.b.warp.source_at(float(swap)))
    middle = float(script.b.warp.source_at((start + end) / 2.0))
    bars = b.bar_times
    return float(bars[int(np.argmin(np.abs(bars - middle)))])


def _variation(
    script: TransitionScript, a: SongInfo | None, b: SongInfo, start: float, end: float
) -> Variation | None:
    """The duck's variation (`vary.low_duck`, `variations.blends.low_duck`) from both songs' sub
    bass over the stretch they share, or None with the flag off or without A's facts."""
    from selecta.planner_core import variations
    from selecta.planner_core.variations import blends

    if a is None or not variations.vary_on("low_duck"):
        return None
    a_from = a.bar_at(float(script.a.warp.source_at(start)))
    a_to = a.bar_at(float(script.a.warp.source_at(end))) + 1
    b_from = b.bar_at(float(script.b.warp.source_at(start)))
    b_to = b.bar_at(float(script.b.warp.source_at(end))) + 1
    return blends.low_duck(a.sub_bass_mean(a_from, a_to), b.sub_bass_mean(b_from, b_to), b.bpm)


def duck_for(script: TransitionScript, b: SongInfo, a: SongInfo | None = None) -> LowDuck | None:
    """The duck for A under B's kicks in this script, or None where there is nothing to duck.
    With `vary.low_duck` on and A's facts given, its depth and release are the pair's own."""
    found = _duck_and_variation(script, b, a)
    return None if found is None else found[0]


def _duck_and_variation(
    script: TransitionScript, b: SongInfo, a: SongInfo | None
) -> tuple[LowDuck, Variation | None] | None:
    if not script.expects_beats_aligned or script.meta.get("stem_lanes"):
        return None
    if script.a.stem is not None or script.b.stem is not None or b.bar_times.size == 0:
        return None
    found = shared_lows(script)
    if found is None:
        return None
    start, end = found
    warp = script.b.warp
    middle = float(warp.source_at((start + end) / 2.0))
    bar_source = b.period * b.beats_per_bar
    bar = float(
        warp.output_at(middle + bar_source / 2.0) - warp.output_at(middle - bar_source / 2.0)
    )
    beat = bar / max(int(b.beats_per_bar), 1)
    if bar <= 0.0 or end - start < 2.0 * beat:
        return None
    hits = kicks(b, float(warp.source_at(start)), float(warp.source_at(end)))
    if len(hits) < 2:
        return None
    varied = _variation(script, a, b, start, end)
    duck = LowDuck(
        start=start,
        end=end,
        hits=tuple(round(hit, 6) for hit in hits),
        ramp=min(bar, (end - start) / 2.0),
        release=bar / (PATTERN_STEPS if varied is None else int(varied["release_steps"])),
        depth_db=DEPTH_DB if varied is None else float(varied["depth_db"]),
        swap=round(_swap_source(script, b, start, end), 6),
    )
    return duck, varied


def apply(script: TransitionScript, a: SongInfo, b: SongInfo) -> TransitionScript:
    """`script` with A's low end ducked under each of B's kicks where both low ends sound; as it
    was where they never share, or B has no kicks to duck under."""
    if script.a.low_duck is not None:
        return script
    found = _duck_and_variation(script, b, a)
    if found is None:
        return script
    duck, varied = found
    listed = script.meta.get(META_KEY)
    techniques = [str(name) for name in listed] if isinstance(listed, (list, tuple)) else []
    meta = {**script.meta, META_KEY: list(dict.fromkeys([*techniques, "low_duck"]))}
    if varied is not None:
        from selecta.planner_core import variations

        meta = variations.recorded(meta, varied)
    ducked = replace(script, a=replace(script.a, low_duck=duck), meta=meta)
    return require(ducked, "low_duck")


__all__ = ["apply", "duck_for", "kicks", "kicks_through", "shared_lows", "swap_beats"]
