"""Beatmatched moves. One low end at all times, because two kicks in one band fight each other."""

from __future__ import annotations

import numpy as np

from selecta import flags
from selecta.analysis.song import Cue, SongInfo
from selecta.planner_core import variations
from selecta.planner_core.fit import fold_ratio
from selecta.planner_core.recipes.timing import BlendTiming, blend_timing, tempo_gap
from selecta.planner_core.rhythm import one_drummer
from selecta.planner_core.shaping import shape_for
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


def _low_curves(
    swap: float, beat: float, *, swap_beats: float = 1.0, mid_dip: float = 0.58
) -> tuple[Curve, Curve]:
    """Constant-power bass swap across `swap_beats` (1 beat snap for techno/DnB/amapiano vs
    2-4 beat glide for melodic/trance) with a crossover dip at the midpoint so coherent kicks
    never double sub-bass headroom."""
    half = max(beat * swap_beats, beat * 0.5) / 2.0
    a_low = Curve([(swap - half, 1.0), (swap, mid_dip), (swap + half, 0.0)])
    b_low = Curve([(swap - half, 0.0), (swap, mid_dip), (swap + half, 1.0)])
    return a_low, b_low


def _mid_carve_curve(start: float, swap: float, end: float, carve: float) -> Curve:
    """Gentle outgoing mid scoop while both songs overlap, creating a clean pocket for B."""
    if carve >= 0.99:
        return Curve.constant(1.0)
    ramp = max((swap - start) * 0.35, 0.25)
    return Curve([(start, 1.0), (start + ramp, carve), (end, carve)])


GAP_BEATS = 2.0
"""A bass gap (`vary.bass_swap_blend`): A's bass leaves this many beats before the line, and B's
lands on it."""


def _gap_curves(swap: float, beat: float) -> tuple[Curve, Curve]:
    """A's bass out over an eighth of a beat, `GAP_BEATS` before the line; B's in over a
    sixteenth, landing on it."""
    out = swap - GAP_BEATS * beat
    a_low = Curve([(out - beat / 8.0, 1.0), (out, 0.0)])
    b_low = Curve([(swap - beat / 16.0, 0.0), (swap, 1.0)])
    return a_low, b_low


def _varied_trade(
    varied: variations.Variation | None,
    swap: float,
    beat: float,
    start: float,
    end: float,
    swap_beats: float,
    mid_dip: float,
) -> tuple[Curve, Curve] | None:
    """The low curves for the trade `varied` chose, or None for today's (or one that doesn't fit
    inside the overlap)."""
    if varied is None or varied["trade"] == "line":
        return None
    if varied["trade"] == "gap":
        if swap - GAP_BEATS * beat - beat / 8.0 <= start:
            return None
        return _gap_curves(swap, beat)
    beats = max(float(varied["trade_beats"]), swap_beats)
    half = beat * beats / 2.0
    if swap - half < start or swap + half > end:
        return None
    return _low_curves(swap, beat, swap_beats=beats, mid_dip=mid_dip)


def _is_safe_outro_intro(a: SongInfo, b: SongInfo, exit_cue: Cue, entry_cue: Cue) -> bool:
    in_intro = (
        entry_cue.kind in ("song start", "intro")
        or b.section_label_at(entry_cue.bar) == "intro"
        or entry_cue.time <= 25.0
    )
    late_exit = (
        exit_cue.kind == "outro"
        or a.section_label_at(max(exit_cue.bar - 1, 0)) in ("outro", "break")
        or (a.duration > 0 and exit_cue.time >= a.duration * 0.60)
    )
    return in_intro and late_exit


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
    shaping = flags.on("planner.move_shaping")
    shape = shape_for(a, b, exit_cue, entry_cue, bars, "bass_swap_blend") if shaping else None
    span_a = (end - start) * (shape.fade_share_a if shape else _FADE_SHARE)
    span_b = (end - start) * (shape.fade_share_b if shape else _FADE_SHARE)
    if swap_at is None:
        swap_at = shape.swap_at if shape else _swap_position(a, b, exit_cue.bar, entry_cue.bar)
    drummer = shape.one_drummer if shape else one_drummer(a, b, exit_cue.bar, entry_cue.bar, bars)
    if drummer or (shape and bars >= 8):
        swap_at = _phrase_swap(bars, swap_at)
    swap = _swap_time(timing, bars, a.beats_per_bar, swap_at)
    swap_beats = shape.swap_beats if shape else 1.0
    mid_dip = shape.swap_mid_dip if shape else 0.58
    a_low, b_low = _low_curves(swap, timing.master_period, swap_beats=swap_beats, mid_dip=mid_dip)
    varied = (
        None if drummer else variations.choose("bass_swap_blend", a, b, exit_cue, entry_cue, bars)
    )
    if varied is not None:
        traded = _varied_trade(varied, swap, timing.master_period, start, end, swap_beats, mid_dip)
        if traded is None and varied["trade"] != "line":
            varied = None  # the trade doesn't fit in this overlap: today's blend, as recorded
        elif traded is not None:
            a_low, b_low = traded
    meta: dict = {
        "bars": bars,
        "swap": swap,
        "swap_at": swap_at,
        "period": timing.master_period,
        "a_duration": float(a.duration),
    }
    if _is_safe_outro_intro(a, b, exit_cue, entry_cue):
        meta["safe_outro_intro"] = True
    if shape:
        meta["playbook"] = shape.playbook
    a_mid = (
        _mid_carve_curve(start, swap, end, shape.mid_carve_a)
        if shape and shape.mid_carve_a < 0.99
        else Curve.constant(1.0)
    )
    a_part = Part(
        song=a, warp=timing.a_warp, gain=fade_out(end - span_a, end), low=a_low, mid=a_mid
    )
    b_part = Part(song=b, warp=timing.b_warp, gain=fade_in(start, start + span_b), low=b_low)
    if varied is not None and varied["entry"] == "highs_first":
        # B's highs first, over the overlap's first quarter; its mids from a quarter in, by
        # half way (or the swap, if sooner); its bass on the swap, as always
        quarter = (end - start) / 4.0
        mids_in = min(start + 2.0 * quarter, swap)
        if mids_in > start + quarter + 1e-3:
            b_part.gain = fade_in(start, start + quarter)
            b_part.mid = Curve([(start + quarter, 0.0), (mids_in, 1.0)])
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
        meta=variations.recorded(meta, varied),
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
    shaping = flags.on("planner.move_shaping")
    shape = shape_for(a, b, exit_cue, entry_cue, bars, "filter_sweep") if shaping else None
    if swap_at is None:
        swap_at = shape.swap_at if shape else _swap_position(a, b, exit_cue.bar, entry_cue.bar)
    drummer = shape.one_drummer if shape else False
    if drummer or (shape and bars >= 8):
        swap_at = _phrase_swap(bars, swap_at)
    swap = _swap_time(timing, bars, a.beats_per_bar, swap_at)
    a_low, b_low = _low_curves(
        swap,
        timing.master_period,
        swap_beats=shape.swap_beats if shape else 1.0,
        mid_dip=shape.swap_mid_dip if shape else 0.58,
    )
    fade_a = (end - start) * (shape.fade_share_a if shape else 0.35)
    fade_b = (end - start) * (shape.fade_share_b if shape else 0.35)
    hp_from = shape.hpf_start_hz if shape else 30.0
    hp_to = shape.hpf_end_hz if shape else 2000.0
    lp_from = shape.lpf_start_hz if shape else 300.0
    lp_to = shape.lpf_end_hz if shape else 20000.0
    a_mid = (
        _mid_carve_curve(start, swap, end, shape.mid_carve_a)
        if shape and shape.mid_carve_a < 0.99
        else Curve.constant(1.0)
    )
    varied = variations.choose("filter_sweep", a, b, exit_cue, entry_cue, bars)
    a_part = Part(
        song=a,
        warp=timing.a_warp,
        gain=fade_out(end - fade_a, end),
        low=a_low,
        mid=a_mid,
        highpass=sweep(start, end, hp_from, hp_to),
    )
    b_part = Part(
        song=b,
        warp=timing.b_warp,
        gain=fade_in(start, start + fade_b),
        low=b_low,
        lowpass=sweep(start, end, lp_from, lp_to),
    )
    if varied is not None:
        # late: A's filter waits for the overlap's second half, so its voice rides B's beat
        # longer; darken: A closes down to its lows and B arrives high-passed, highs first
        a_from = start + (end - start) / 2.0 if varied["late"] else start
        if varied["direction"] == "darken":
            a_part.highpass = None
            a_part.lowpass = sweep(a_from, end, lp_to, lp_from)
            b_part.lowpass = None
            b_part.highpass = sweep(start, end, hp_to, hp_from) if varied["filter_b"] else None
        else:
            a_part.highpass = sweep(a_from, end, hp_from, hp_to)
            if not varied["filter_b"]:
                b_part.lowpass = None
    meta: dict = {
        "bars": bars,
        "swap": swap,
        "swap_at": swap_at,
        "period": timing.master_period,
        "a_duration": float(a.duration),
    }
    if _is_safe_outro_intro(a, b, exit_cue, entry_cue):
        meta["safe_outro_intro"] = True
    if shape:
        meta["playbook"] = shape.playbook
    if drummer:
        a_part.high, b_part.high = _high_curves(swap, timing.master_period)
        meta["one_drummer"] = True
    return TransitionScript(
        style="filter_sweep",
        duration=timing.duration,
        a=a_part,
        b=b_part,
        overlap=(start, end),
        expects_beats_aligned=True,
        meta=variations.recorded(meta, varied),
    )


def double_drop(
    a: SongInfo,
    b: SongInfo,
    exit_cue: Cue,
    entry_cue: Cue,
    bars: int = 16,
    **options,
) -> TransitionScript | None:
    """Synchronized double drop for DnB, bass, and high-energy dance sets: brings B's build in
    bar-for-bar alongside A's build with B's sub held out and LPF opening, slams both drops
    together at the midpoint phrase line while handing the sub-bass cleanly to B, then filters
    A out cleanly at the end of the drop phrase."""
    if bars < 8:
        return None
    timing = blend_timing(a, b, exit_cue.bar, entry_cue.bar, bars, fold=fold_ratio(a, b))
    if timing is None:
        return None
    start, end = timing.overlap_start, timing.overlap_end
    beat = timing.master_period
    drop_bar = max(4, (bars // 2 // 4) * 4)
    bar_s = (end - start) / bars
    drop_time = start + drop_bar * bar_s
    # Crisp 1-beat sub-bass handover right on the double-drop downbeat (one bass at a time!)
    a_low, b_low = _low_curves(drop_time, beat, swap_beats=1.0, mid_dip=0.52)
    a_part = Part(
        song=a,
        warp=timing.a_warp,
        gain=fade_out(drop_time, end),
        low=a_low,
        mid=Curve([(start, 1.0), (drop_time, 0.85), (end, 0.72)]),
        highpass=sweep(drop_time, end, 40.0, 2200.0),
    )
    b_part = Part(
        song=b,
        warp=timing.b_warp,
        gain=fade_in(start, drop_time),
        low=b_low,
        lowpass=sweep(start, drop_time, 450.0, 20000.0),
    )
    return TransitionScript(
        style="double_drop",
        duration=timing.duration,
        a=a_part,
        b=b_part,
        overlap=(start, end),
        expects_beats_aligned=True,
        meta={
            "bars": bars,
            "swap": drop_time,
            "swap_at": drop_bar / bars,
            "period": beat,
            "double_drop": True,
            "a_duration": float(a.duration),
        },
    )
