"""Beatmatched moves. One low end at all times, because two kicks in one band fight each other."""

from __future__ import annotations

import numpy as np

from selecta.analysis.song import Cue, SongInfo
from selecta.planner_core.fit import fold_ratio
from selecta.planner_core.recipes.timing import BlendTiming, blend_timing, tempo_gap
from selecta.planner_core.rhythm import one_drummer
from selecta.render.script import Curve, Part, TransitionScript, fade_in, fade_out, sweep

_FADE_SHARE = 0.65
RAMP_MIN_GAP = 0.05
RAMP_LONG_BEATS = 32


def _nearby_mean(song: SongInfo, values: np.ndarray, bar: int) -> float:
    """Read a small local arrangement window instead of steering a move from track averages."""
    if values.size == 0:
        return 0.0
    index = int(np.clip(bar, 0, values.size - 1))
    return float(np.mean(values[max(0, index - 2) : min(values.size, index + 2)]))


def _swap_position(a: SongInfo, b: SongInfo, exit_bar: int, entry_bar: int) -> float:
    """Keep A's bass a little longer when B lands in a denser, bass-heavy section."""
    low_delta = _nearby_mean(b, b.low_share_bars, entry_bar) - _nearby_mean(
        a, a.low_share_bars, exit_bar
    )
    energy_delta = _nearby_mean(b, b.energy_bars, entry_bar) - _nearby_mean(
        a, a.energy_bars, exit_bar
    )
    return float(np.clip(0.5 + 0.12 * low_delta + 0.06 * energy_delta, 0.38, 0.62))


def _swap_time(timing: BlendTiming, bars: int, beats_per_bar: int, swap_at: float) -> float:
    """Trade the bass on a bar line, never between bars."""
    bar_seconds = (timing.overlap_end - timing.overlap_start) / bars
    swap_bar = max(1, round(bars * swap_at))
    return timing.overlap_start + swap_bar * bar_seconds


def _low_curves(swap: float, beat: float) -> tuple[Curve, Curve]:
    """Constant-power bass swap across one beat with a gentle -1.5 dB crossover dip at the
    midpoint so coherent kicks never double the sub-bass headroom."""
    half = beat / 2.0
    a_low = Curve([(swap - half, 1.0), (swap, 0.58), (swap + half, 0.0)])
    b_low = Curve([(swap - half, 0.0), (swap, 0.58), (swap + half, 1.0)])
    return a_low, b_low


def bass_swap_blend(
    a: SongInfo,
    b: SongInfo,
    exit_cue: Cue,
    entry_cue: Cue,
    bars: int = 16,
    swap_at: float | None = None,
    **options,
) -> TransitionScript | None:
    timing = blend_timing(a, b, exit_cue.bar, entry_cue.bar, bars, fold=fold_ratio(a, b))
    if timing is None:
        return None
    start, end = timing.overlap_start, timing.overlap_end
    span = (end - start) * _FADE_SHARE
    swap_at = _swap_position(a, b, exit_cue.bar, entry_cue.bar) if swap_at is None else swap_at
    drummer = one_drummer(a, b, exit_cue.bar, entry_cue.bar, bars)
    if drummer:
        swap_at = _phrase_swap(bars, swap_at)
    swap = _swap_time(timing, bars, a.beats_per_bar, swap_at)
    a_low, b_low = _low_curves(swap, timing.master_period)
    meta = {"bars": bars, "swap": swap, "swap_at": swap_at, "period": timing.master_period}
    a_part = Part(song=a, warp=timing.a_warp, gain=fade_out(end - span, end), low=a_low)
    b_part = Part(song=b, warp=timing.b_warp, gain=fade_in(start, start + span), low=b_low)
    if drummer:
        # one drummer: B's highs (hats, the snare's crack) wait with its kick, and A's go with
        # its kick, all on the phrase line. Without stems this is by frequency band, so the
        # snare's body in the mids still overlaps.
        a_part.high, b_part.high = _high_curves(swap, timing.master_period)
        meta["one_drummer"] = True
    return TransitionScript(
        style="bass_swap_blend",
        duration=timing.duration,
        a=a_part,
        b=b_part,
        overlap=(start, end),
        expects_beats_aligned=True,
        meta=meta,
    )


ONE_DRUMMER_HIGH_DOWN = 0.1
"""How far the waiting song's high band sits, -20 dB: its hats gone, its top end not dead."""
PHRASE_BARS = 4


def _phrase_swap(bars: int, swap_at: float) -> float:
    """The swap moved to the nearest 4-bar line inside the overlap, so the drums change hands
    where a phrase turns. An overlap too short for one stays where it was."""
    if bars < 2 * PHRASE_BARS:
        return swap_at
    line = PHRASE_BARS * round(bars * swap_at / PHRASE_BARS)
    return min(max(line, PHRASE_BARS), bars - PHRASE_BARS) / bars


def _high_curves(swap: float, beat: float) -> tuple[Curve, Curve]:
    down = ONE_DRUMMER_HIGH_DOWN
    a_high = Curve([(swap - beat / 2, 1.0), (swap + beat / 2, down)])
    b_high = Curve([(swap - beat / 2, down), (swap + beat / 2, 1.0)])
    return a_high, b_high


def tempo_ramp(
    a: SongInfo,
    b: SongInfo,
    exit_cue: Cue,
    entry_cue: Cue,
    bars: int = 4,
    swap_at: float | None = None,
    **options,
) -> TransitionScript | None:
    """Carry a wider tempo gap the way a DJ rides the pitch fader. A drifts over eight bars to a
    tempo the two songs meet at, they overlap briefly in time, and B drifts on to its own speed.
    Each song only moves about half the gap, and neither change is sudden."""
    if tempo_gap(a, b) < RAMP_MIN_GAP:
        return None
    timing = blend_timing(a, b, exit_cue.bar, entry_cue.bar, bars, ramp_beats=RAMP_LONG_BEATS)
    if timing is None:
        return None
    start, end = timing.overlap_start, timing.overlap_end
    span = (end - start) * _FADE_SHARE
    swap_at = _swap_position(a, b, exit_cue.bar, entry_cue.bar) if swap_at is None else swap_at
    swap = _swap_time(timing, bars, a.beats_per_bar, swap_at)
    a_low, b_low = _low_curves(swap, timing.master_period)
    return TransitionScript(
        style="tempo_ramp",
        duration=timing.duration,
        a=Part(song=a, warp=timing.a_warp, gain=fade_out(end - span, end), low=a_low),
        b=Part(song=b, warp=timing.b_warp, gain=fade_in(start, start + span), low=b_low),
        overlap=(start, end),
        expects_beats_aligned=True,
        meta={"bars": bars, "swap": swap, "swap_at": swap_at, "period": timing.master_period},
    )


def filter_sweep(
    a: SongInfo,
    b: SongInfo,
    exit_cue: Cue,
    entry_cue: Cue,
    bars: int = 8,
    swap_at: float | None = None,
    **options,
) -> TransitionScript | None:
    timing = blend_timing(a, b, exit_cue.bar, entry_cue.bar, bars, fold=fold_ratio(a, b))
    if timing is None:
        return None
    start, end = timing.overlap_start, timing.overlap_end
    swap_at = _swap_position(a, b, exit_cue.bar, entry_cue.bar) if swap_at is None else swap_at
    swap = _swap_time(timing, bars, a.beats_per_bar, swap_at)
    a_low, b_low = _low_curves(swap, timing.master_period)
    fade = (end - start) * 0.35
    return TransitionScript(
        style="filter_sweep",
        duration=timing.duration,
        a=Part(
            song=a,
            warp=timing.a_warp,
            gain=fade_out(end - fade, end),
            low=a_low,
            highpass=sweep(start, end, 30.0, 2000.0),
        ),
        b=Part(
            song=b,
            warp=timing.b_warp,
            gain=fade_in(start, start + fade),
            low=b_low,
            lowpass=sweep(start, end, 300.0, 20000.0),
        ),
        overlap=(start, end),
        expects_beats_aligned=True,
        meta={"bars": bars, "swap": swap, "swap_at": swap_at, "period": timing.master_period},
    )
