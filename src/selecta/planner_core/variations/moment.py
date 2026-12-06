"""The facts every variation chooser reads, measured once for a pair at its two cues.

Each fact is something a DJ hears before choosing how to do a move (docs/research/
move-variations.md): how fast each song is and how far apart, whether the genre family changes,
how hard A is hitting into its exit and whether it is falling away, what B lands on and how hard,
whether A is singing into the exit and where its last line started, how soon B sings and whether
it starts a line just before its downbeat, and each side's sub-bass and brightness.

Pure: reads only `SongInfo` facts. A fact a song doesn't have reads as no opinion (a neutral
value), never as a guess.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

from selecta.analysis.song import Cue, SongInfo
from selecta.planner_core.playbooks import pair_playbook

HITS = frozenset({"drop", "chorus", "before chorus", "hook"})
"""Entry cues that land on something."""
PICKUP_MOST_BEATS = 1.1
PICKUP_LEAST_BEATS = 0.2
"""B starts a line this many beats before its downbeat: a pickup the move can land on."""
LINE_END_REACH_BEATS = 1.0
"""A's last line ends within this many beats of the exit to count as ending there."""
UNKNOWN_VOICE = 0.4
"""How much a song sings where nothing says (no lyrics, no heard voice): between quiet (0.3) and
singing (0.5), so no chooser reads silence or a voice into it."""
UNKNOWN_RUNWAY = 0.5
"""B's runway where nothing says when it sings: neither early (under 0.4) nor roomy (0.65 up).
`shaping._vocal_room_ratio` reads it as 0.35, which sets the same standard echo time."""


@dataclass(frozen=True)
class Moment:
    """What the choosers know about one transition, A out at `exit_cue` into B at `entry_cue`."""

    bpm_a: float
    bpm_b: float
    beat_a: float
    beat_b: float
    bar_a: float
    """Seconds in one of A's bars."""
    bar_b: float
    bars: int
    """The move's overlap length in bars (0 for a move with no overlap)."""
    gap: float
    """Tempo gap, `abs(a.bpm / b.bpm - 1)`."""
    family_change: bool
    playbook: str
    a_energy: float
    """A's energy over its last two bars before the exit, 0 to 1."""
    a_trend: float
    """A's last two bars against the four before them: below 0 when A is falling away."""
    b_energy: float
    """B's energy over its first two bars from the entry."""
    lift: float
    """`b_energy - a_energy`: above 0 when B comes in harder."""
    b_kind: str
    b_hits: bool
    """B lands on a drop, a chorus, a hook, or its energy stepping up."""
    a_sings_end: float
    """How much A sings in its last bar, 0 to 1 (`UNKNOWN_VOICE` when nothing says)."""
    a_sings_overlap: float
    """How much A sings over its last `bars` bars (the overlap of a blend)."""
    a_line_start: float | None
    """Seconds before the exit where A's last line starts, when that line ends at the exit
    (synced lyrics only)."""
    b_sings_in: float
    """How much B sings in its first bar, 0 to 1 (`UNKNOWN_VOICE` when nothing says)."""
    b_runway: float
    """0 when B sings at once, 1 with two beats or more before it does
    (`shaping._vocal_room_ratio`; `UNKNOWN_RUNWAY` when nothing says)."""
    b_pickup: float | None
    """Beats before B's downbeat where its first line starts, when it starts a line on a pickup
    (synced lyrics only)."""
    a_sub: float
    b_sub: float
    a_low: float
    b_low: float
    a_bright: float
    """A's spectral centroid near the exit, in Hz (1800 when unknown)."""
    b_bright: float
    outro: bool
    """A leaves from its outro or the end of a section that closes the song."""
    phrase_line: bool
    """A's exit sits on one of its phrase lines."""
    a_voice_bars: int | None = None
    """Vocals out only: how many bars A's voice can play alone before the exit
    (`recipes.acapella.voice_bars`), None where it can't."""
    one_drummer: bool = False
    """Blends only: the pair has one drummer at a time (`rhythm.one_drummer`)."""

    @property
    def big_jump(self) -> bool:
        return self.gap >= 0.15 or self.family_change

    @property
    def into_hit(self) -> bool:
        """B lands on something at least as hard as A is playing."""
        return self.b_hits and self.lift >= -0.02


def _mean(values: np.ndarray | None, start: int, end: int, default: float) -> float:
    if values is None or values.size == 0:
        return default
    lo = int(np.clip(start, 0, values.size - 1))
    hi = int(np.clip(end, lo + 1, values.size))
    return float(np.mean(values[lo:hi]))


def _sings(song: SongInfo, bar: int) -> float:
    found = song.vocal_activity_at(bar)
    return UNKNOWN_VOICE if found is None else float(found)


def _voice_unknown(song: SongInfo) -> bool:
    return (
        not song.instrumental
        and not song.vocals_known
        and (song.vocal_bars is None or song.vocal_bars.size == 0)
    )


def _sings_over(song: SongInfo, start: int, end: int) -> float:
    if end <= start:
        return _sings(song, start)
    return float(np.mean([_sings(song, bar) for bar in range(start, end)]))


def _last_line(a: SongInfo, exit_cue: Cue) -> Any:
    """A's last lyric line, when it ends within `LINE_END_REACH_BEATS` of the exit, or None."""
    if not a.vocals_known or not a.lines:
        return None
    reach = LINE_END_REACH_BEATS * a.period
    ending = [line for line in a.lines if exit_cue.time - reach <= line.end <= exit_cue.time + 0.1]
    return max(ending, key=lambda line: line.end) if ending else None


def _last_line_start(a: SongInfo, exit_cue: Cue) -> float | None:
    last = _last_line(a, exit_cue)
    return None if last is None else max(0.0, float(exit_cue.time - last.start))


def last_line_end(a: SongInfo, exit_cue: Cue) -> float | None:
    """Where A's last line ends (seconds of A), when it ends within a beat of the exit (synced
    lyrics only): the word an echo can catch."""
    last = _last_line(a, exit_cue)
    return None if last is None else float(last.end)


def _pickup(b: SongInfo, entry_cue: Cue) -> float | None:
    if not b.vocals_known or not b.lines:
        return None
    beat = b.period
    for line in b.lines:
        before = (entry_cue.time - line.start) / beat
        if PICKUP_LEAST_BEATS <= before <= PICKUP_MOST_BEATS:
            return round(float(before), 3)
    return None


def _runway(b: SongInfo, entry_cue: Cue) -> float:
    from selecta.planner_core.shaping import _vocal_room_ratio

    if _voice_unknown(b):
        return UNKNOWN_RUNWAY
    return float(_vocal_room_ratio(b, entry_cue))


def _voice_bars(a: SongInfo, exit_cue: Cue) -> int | None:
    from selecta.planner_core.recipes.acapella import voice_bars

    return voice_bars(a, int(exit_cue.bar))


def _one_drummer(a: SongInfo, b: SongInfo, exit_cue: Cue, entry_cue: Cue, bars: int) -> bool:
    from selecta.planner_core.rhythm import one_drummer

    return bool(one_drummer(a, b, int(exit_cue.bar), int(entry_cue.bar), int(bars)))


BLENDS = frozenset({"bass_swap_blend", "filter_sweep"})


def moment_for(
    a: SongInfo, b: SongInfo, exit_cue: Cue, entry_cue: Cue, bars: int, move: str = ""
) -> Moment:
    """The facts for A out at `exit_cue` into B at `entry_cue` over `bars` bars. The facts only
    one move reads are measured for that `move` alone."""
    out, enter = int(exit_cue.bar), int(entry_cue.bar)
    a_energy = _mean(a.energy_bars, out - 2, out, a.energy)
    a_before = _mean(a.energy_bars, out - 6, out - 2, a_energy)
    b_energy = _mean(b.energy_bars, enter, enter + 2, b.energy)
    span = max(int(bars), 4)
    exit_label = a.section_label_at(max(out - 1, 0)) or ""
    return Moment(
        bpm_a=float(a.bpm),
        bpm_b=float(b.bpm),
        beat_a=float(a.period),
        beat_b=float(b.period),
        bar_a=float(a.period * a.beats_per_bar),
        bar_b=float(b.period * b.beats_per_bar),
        bars=int(bars),
        gap=float(abs(a.bpm / b.bpm - 1.0)),
        family_change=a.family != b.family,
        playbook=pair_playbook(a, b).name,
        a_energy=a_energy,
        a_trend=a_energy - a_before,
        b_energy=b_energy,
        lift=b_energy - a_energy,
        b_kind=str(entry_cue.kind),
        b_hits=entry_cue.kind in HITS or bool(b.arrival_at(entry_cue.time)),
        a_sings_end=_sings(a, out - 1),
        a_sings_overlap=_sings_over(a, out - max(int(bars), 1), out),
        a_line_start=_last_line_start(a, exit_cue),
        b_sings_in=_sings(b, enter),
        b_runway=_runway(b, entry_cue),
        b_pickup=_pickup(b, entry_cue),
        a_sub=a.sub_bass_mean(out - span, out),
        b_sub=b.sub_bass_mean(enter, enter + span),
        a_low=_mean(a.low_share_bars, out - 2, out, 0.3),
        b_low=_mean(b.low_share_bars, enter, enter + 2, 0.3),
        a_bright=a.centroid_mean(out - 4, out),
        b_bright=b.centroid_mean(enter, enter + 4),
        outro=exit_cue.kind == "outro" or exit_label in {"outro", "end"},
        phrase_line=a.phrase_starts().get(out, 0.0) >= 0.6,
        a_voice_bars=_voice_bars(a, exit_cue) if move == "acapella_out" else None,
        one_drummer=_one_drummer(a, b, exit_cue, entry_cue, bars) if move in BLENDS else False,
    )


__all__ = ["HITS", "UNKNOWN_RUNWAY", "UNKNOWN_VOICE", "Moment", "last_line_end", "moment_for"]
