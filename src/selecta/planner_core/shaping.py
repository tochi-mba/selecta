"""Per-track-pair parametric move shaping (`planner.move_shaping`).

Every transition recipe receives a `MoveShape` tailored to the exact two tracks at those exact
exit/entry bars: bass-swap timing, glide width, crossover dip depth, conditional mid-clash carve,
one-drummer hat/swing protection, brightness-matched HPF/LPF trajectories, BPM-musical echo
subdivisions, bass-aware FX return high-pass, and tension sweep / vinyl brake durations.

Pure module: reads only `SongInfo` facts.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from selecta import flags
from selecta.analysis.song import Cue, SongInfo
from selecta.planner_core import low_duck
from selecta.planner_core.fit import fold_ratio, timbre_window_similarity
from selecta.planner_core.harmony import excess_roughness
from selecta.planner_core.playbooks import pair_playbook
from selecta.planner_core.rhythm import one_drummer


@dataclass(frozen=True)
class MoveShape:
    """Tailored sonic parameters for one transition between song A and song B."""

    playbook: str
    # Blend & bass swap shaping
    swap_at: float = 0.50
    swap_beats: float = 1.0
    swap_mid_dip: float = 0.58
    fade_share_a: float = 0.65
    fade_share_b: float = 0.65
    mid_carve_a: float = 1.0
    one_drummer: bool = False
    # Filter sweep trajectories (Hz)
    hpf_start_hz: float = 30.0
    hpf_end_hz: float = 2000.0
    lpf_start_hz: float = 300.0
    lpf_end_hz: float = 20000.0
    # Echo / delay / wash FX shaping
    echo_delay_beats: float = 1.0
    echo_feedback: float = 0.30
    echo_wet: float = 0.24
    fx_return_hp_hz: float = 320.0
    wash_wet: float = 0.24
    wash_decay_s: float = 1.45
    # Energy / tension shaping
    tension_sweep_bars: int = 2
    tension_hp_end_hz: float = 480.0
    brake_beats: float = 1.5
    roll_min_subdiv: int = 8  # 1/8 beat rolls <= 145 BPM, 1/4 beat rolls > 145 BPM


def _nearby(values: np.ndarray | None, bar: int, span: int = 2, default: float = 0.0) -> float:
    if values is None or values.size == 0:
        return default
    lo = max(0, min(bar - span, values.size - 1))
    hi = max(lo + 1, min(bar + span, values.size))
    return float(np.mean(values[lo:hi]))


def echo_beats_for(bpm: float, vocal_room: float) -> float:
    """A shaped echo's time in beats for A's tempo and B's vocal runway (`_vocal_room_ratio`)."""
    if bpm >= 150.0:
        return 0.5  # crisp eighth-note / half-beat tail for DnB/jungle
    if 115.0 <= bpm <= 138.0 and vocal_room >= 0.65:
        return 0.75  # classic dotted-eighth club echo when B leaves room
    return 1.0


def brake_beats_for(bpm: float) -> float:
    """A shaped vinyl brake's length in beats for A's tempo."""
    return 1.0 if bpm <= 105.0 else (2.0 if bpm >= 145.0 else 1.5)


def _vocal_room_ratio(song: SongInfo, entry_cue: Cue) -> float:
    """0.0 (instant vocal at entry) to 1.0 (2+ beats of clean vocal runway)."""
    beat = song.period
    if song.instrumental:
        return 1.0
    if song.vocals_known:
        next_line = min(
            (line.start for line in song.lines if line.start >= entry_cue.time), default=None
        )
        if next_line is None:
            return 1.0
        return float(np.clip((next_line - entry_cue.time) / max(beat * 2.0, 1e-6), 0.0, 1.0))
    if song.vocal_bars is not None and song.vocal_bars.size:
        b = int(np.clip(entry_cue.bar, 0, song.vocal_bars.size - 1))
        act = float(song.vocal_bars[b])
        if act < 0.25:
            return 0.90
        if act < 0.45:
            return 0.55
        return 0.15
    return 0.35


def _overlap_roughness(a: SongInfo, b: SongInfo, exit_bar: int, entry_bar: int, bars: int) -> float:
    if a.chroma_bars is None or b.chroma_bars is None or bars <= 0:
        return 0.0
    b_bars = max(int(round(bars * fold_ratio(a, b))), 1)
    ca = a.chroma_bars[max(exit_bar - bars, 0) : max(exit_bar, 1)]
    cb = b.chroma_bars[max(entry_bar, 0) : max(entry_bar + b_bars, 1)]
    if ca.size == 0 or cb.size == 0:
        return 0.0
    return float(max(0.0, excess_roughness(ca.mean(axis=0), cb.mean(axis=0))))


def shape_for(
    a: SongInfo,
    b: SongInfo,
    exit_cue: Cue,
    entry_cue: Cue,
    bars: int,
    style: str,
) -> MoveShape:
    """Compute a tailored `MoveShape` from the exact audio anatomy of A and B at these cues."""
    pb = pair_playbook(a, b)
    a_low = _nearby(a.low_share_bars, exit_cue.bar, 2, 0.30)
    b_low = _nearby(b.low_share_bars, entry_cue.bar, 2, 0.30)
    a_energy = _nearby(a.energy_bars, exit_cue.bar, 2, a.energy)
    b_energy = _nearby(b.energy_bars, entry_cue.bar, 2, b.energy)
    a_sub = a.sub_bass_mean(max(exit_cue.bar - max(bars, 4), 0), exit_cue.bar)
    b_sub = b.sub_bass_mean(entry_cue.bar, entry_cue.bar + max(bars, 4))
    a_cent = a.centroid_mean(max(exit_cue.bar - max(bars, 4), 0), exit_cue.bar)
    b_cent = b.centroid_mean(entry_cue.bar, entry_cue.bar + max(bars, 4))

    # 1. Bass swap timing, speed & midpoint dip
    low_delta = b_low - a_low
    energy_delta = b_energy - a_energy
    swap_at = float(np.clip(0.50 + 0.12 * low_delta + 0.06 * energy_delta, 0.36, 0.64))
    if pb.protect_log_drum:
        # Never risk two log-drum sub basslines overlapping: crisp 1-beat swap with deeper dip
        swap_beats = 1.0
        swap_mid_dip = 0.52
    else:
        swap_beats = pb.bass_swap_beats if bars >= 16 else min(pb.bass_swap_beats, 2.0)
        # Heavy 808/sub tracks benefit from a deeper crossover dip (-2.5 dB vs -1.5 dB)
        both_sub_heavy = a_sub >= 0.55 and b_sub >= 0.55
        swap_mid_dip = 0.54 if both_sub_heavy else 0.58
        if flags.on("render.low_duck"):
            # the kick duck needs a bar or two of shared low end to work in (`low_duck`)
            swap_beats = low_duck.swap_beats(a, b, entry_cue, bars, swap_beats)

    # 2. Asymmetrical equal-power fade shares to hold perceived loudness within +/-1 LU
    # If B enters softly, bring B up faster; if A exits densely, start A's exit slightly earlier.
    fade_share_b = float(np.clip(0.65 - 0.14 * max(0.0, a_energy - b_energy), 0.48, 0.75))
    fade_share_a = float(np.clip(0.65 + 0.10 * max(0.0, a_energy - b_energy), 0.55, 0.78))
    if style == "filter_sweep":
        fade_share_a = float(np.clip(fade_share_a * 0.62, 0.35, 0.50))
        fade_share_b = float(np.clip(fade_share_b * 0.62, 0.35, 0.50))

    # 3. Conditional mid-clash carving (Mosaikbox < 0.95 timbre / elevated harmonic roughness)
    rough = (
        _overlap_roughness(a, b, exit_cue.bar, entry_cue.bar, max(bars, 4)) if bars >= 4 else 0.0
    )
    timbre_sim = timbre_window_similarity(a, b, exit_cue.bar, entry_cue.bar, max(bars, 4))
    mid_carve_a = 1.0
    if bars >= 4 and (rough > 0.09 or timbre_sim < 0.88):
        # Gentle 1.5-2.5 dB outgoing mid scoop so B's melody/vocals sit in a clean pocket
        pressure = max(rough / 0.20, (0.90 - timbre_sim) * 2.5)
        mid_carve_a = float(np.clip(1.0 - 0.24 * min(pressure, 1.0), 0.74, 0.92))

    # 4. One-drummer hat/swing protection
    drummer = bars >= 4 and one_drummer(a, b, exit_cue.bar, entry_cue.bar, bars)
    if not drummer and bars >= 4 and pb.strict_one_drummer:
        if (
            a.swing_bars is not None
            and b.swing_bars is not None
            and a.swing_bars.size
            and b.swing_bars.size
        ):
            sa = _nearby(a.swing_bars, exit_cue.bar, 2, 0.5)
            sb = _nearby(b.swing_bars, entry_cue.bar, 2, 0.5)
            if abs(sa - sb) >= 0.05:
                drummer = True

    # 5. Brightness-matched filter trajectories (avoid harsh vocal sibilance or muffled intros)
    a_vocal_exit = a.vocal_activity_at(max(exit_cue.bar - 2, 0)) or 0.0
    hpf_start_hz = 35.0 if a_low < 0.25 else 28.0
    hpf_end_hz = 1450.0 if a_vocal_exit >= 0.50 else float(np.clip(a_cent * 1.15, 1600.0, 2800.0))
    lpf_start_hz = float(np.clip(b_cent * 0.28, 280.0, 650.0))
    lpf_end_hz = 20000.0

    # 6. Musical BPM-aware FX tail shaping (echo, delay, reverb)
    vocal_room = _vocal_room_ratio(b, entry_cue)
    echo_delay_beats = echo_beats_for(a.bpm, vocal_room)
    echo_feedback = float(np.clip(0.22 + 0.30 * vocal_room, 0.20, 0.55))
    echo_wet = float(np.clip(0.18 + 0.24 * vocal_room, 0.16, 0.44))
    # Raise FX return high-pass when A is bass-heavy so echo/reverb never muddies B's kick
    fx_return_hp_hz = float(np.clip(280.0 + 480.0 * a_low, 280.0, 520.0))
    wash_wet = float(
        np.clip(0.18 + 0.18 * vocal_room + (0.04 if energy_delta < -0.05 else 0.0), 0.16, 0.42)
    )
    wash_decay_s = float(
        np.clip(1.15 + 0.85 * vocal_room + (0.25 if energy_delta < -0.08 else 0.0), 1.0, 2.3)
    )

    # 7. Energy / tension move shaping
    tension_sweep_bars = 1 if (pb.prefer_short_exits or a.bpm <= 105.0 or a.bpm >= 155.0) else 2
    tension_hp_end_hz = float(np.clip(420.0 + 380.0 * max(0.0, energy_delta + 0.25), 420.0, 720.0))
    brake_beats = brake_beats_for(a.bpm)
    roll_min_subdiv = 4 if a.bpm >= 148.0 else 8

    return MoveShape(
        playbook=pb.name,
        swap_at=round(swap_at, 4),
        swap_beats=swap_beats,
        swap_mid_dip=swap_mid_dip,
        fade_share_a=round(fade_share_a, 4),
        fade_share_b=round(fade_share_b, 4),
        mid_carve_a=round(mid_carve_a, 4),
        one_drummer=drummer,
        hpf_start_hz=round(hpf_start_hz, 1),
        hpf_end_hz=round(hpf_end_hz, 1),
        lpf_start_hz=round(lpf_start_hz, 1),
        lpf_end_hz=lpf_end_hz,
        echo_delay_beats=echo_delay_beats,
        echo_feedback=round(echo_feedback, 3),
        echo_wet=round(echo_wet, 3),
        fx_return_hp_hz=round(fx_return_hp_hz, 1),
        wash_wet=round(wash_wet, 3),
        wash_decay_s=round(wash_decay_s, 3),
        tension_sweep_bars=tension_sweep_bars,
        tension_hp_end_hz=round(tension_hp_end_hz, 1),
        brake_beats=brake_beats,
        roll_min_subdiv=roll_min_subdiv,
    )
