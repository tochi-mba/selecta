"""Where a mashup fits two songs, from their facts alone (`move.mashup`, lane L1).

A mashup lays A's separated voice over B's own instrumental: one or more whole sections of A
(a hook or a verse, the first 8 to 16 bars) ride B's band from a section start of A, and the ride
ends in B's own voice at B's hook. The research (docs/research/dj-craft-2.md, "Mashups") gives
the limits this module keeps:

- a basic mashup carries at least a full verse or chorus, and the two lead voices never sound
  together for long (at most a beat here);
- only A's voice is stretched, by at most 5% (or not at all against a half- or double-time B,
  which shares its pulse), so B's drums are never warped; the stretched voice lasts 56 s at most;
- a pairing is taken only when at least two of four interaction checks pass (AutoMashUpper's
  "mashability" read from bar facts): A's phrase lines meet B's section changes, A leaves a gap
  where B plays a fill, B's energy turns on one of A's phrase starts, and A's hook lands on B's
  strongest bars;
- a pitch move for A's voice is chosen by the least roughness against B's chroma bars (Gebhardt,
  Davies and Seeber), never by key label: within 2 semitones for a sung voice, 4 for rap, a small
  cost for each semitone so no move is made for nothing.

Bars are counted in each song's own bars; with `fold` (B's bars per bar of A) a half-time B
walks half a bar for each of A's. Pure: nothing here reads audio.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from selecta.analysis.song import SongInfo
from selecta.planner_core.fit import fold_ratio
from selecta.planner_core.harmony import excess_roughness

FIRST_SECTION_BARS = (8, 16)
"""The first section of A's run: a whole hook or verse."""
RIDE_GAP_BARS = 8
"""At most this many bars of B's band alone between A's last line and B's hook."""
MAX_STRETCH = 0.05
"""A's voice may be sped up or slowed down by this much at most (4 to 5% is the craft's limit)."""
MAX_VOICE_SECONDS = 56.0
"""The stretched voice lasts no longer than this."""
A_WINDOW_MOST_S = 80.0
B_WINDOW_MOST_S = 90.0
"""The named stem windows each studio splits: A's run a bar either side, B's ride to its hook and
two bars past it."""
HOOK_TAIL_BARS = 2
B_WINDOW_LEAD_S = 0.25
"""B's window starts this far before its entry, so its band can fade in from a clean edge."""
SUNG_SHIFT = 2
RAP_SHIFT = 4
SHIFT_COST = 0.004
"""What each semitone of pitch move costs against the roughness it saves (`excess_roughness`
units, where the harmony limit is 0.16): a move is made only for a clear gain."""
MIN_CHECKS = 2
VOCAL_LEVEL = 0.45
"""A bar's vocal activity (lyrics or `vocal_bars`) at or above this is sung."""
GAP_LEVEL = 0.32
"""...and below this, A leaves room (`SongInfo.bar_vocal_free`'s threshold)."""
ENERGY_TURN = 0.08
"""A step in B's bar energy this big is a turn the ear follows."""
STRONG_SLACK = 0.03
VOICED_LABELS = frozenset({"verse", "chorus"})
WEIGHT_BARS = 4
"""A's beat is weighed over the bars before its section start, the beat B's band replaces."""
SUB_BASS_SLACK = 0.05
"""B's sub bass over the ride may sit at most this far under A's (`sub_bass_bars` share)."""
LEVEL_SLACK_DB = 2.0
"""...and B, as played (with its `gain_db`), at most this many dB under A."""


def beat_weight_holds(a: SongInfo, b: SongInfo, start: int, entry: int, hook: int) -> bool:
    """Whether B's beat carries at least the weight of the one it replaces under A's voice: its
    sub bass (or its low share, where sub bass isn't measured) and its level as played. A voice
    dropped from a heavy beat onto a light one deflates, however well it lines up: the owner heard
    a raspy voice go from a hard beat to a light pop one as "not nice" in both reels (dj-craft-1
    and -2, clip 03: sub bass 0.50 to 0.42, 2.3 dB quieter; the two mashups rated good gained
    sub bass and fell at most 1.7 dB). Unmeasured on either side, it holds."""
    lo = max(start - WEIGHT_BARS, 0)
    if start <= lo or hook <= entry:
        return True

    def mean(values, first: int, last: int) -> float | None:
        if values is None or first >= min(last, values.size):
            return None
        return float(np.mean(values[first : min(last, values.size)]))

    for name in ("sub_bass_bars", "low_share_bars"):
        a_low = mean(getattr(a, name, None), lo, start)
        b_low = mean(getattr(b, name, None), entry, hook)
        if a_low is not None and b_low is not None:
            if b_low < a_low - SUB_BASS_SLACK:
                return False
            break
    a_level = mean(a.rms_db_bars, lo, start)
    b_level = mean(b.rms_db_bars, entry, hook)
    if a_level is None or b_level is None:
        return True
    return b_level + b.gain_db >= a_level + a.gain_db - LEVEL_SLACK_DB


@dataclass(frozen=True)
class MashupPlan:
    """Where a mashup goes, in each song's own bars, and what it needs."""

    a_start_bar: int
    """A's section start, where B's band comes in under A's voice."""
    a_end_bar: int
    """The end of A's run of whole sections: A's voice is done here."""
    b_entry_bar: int
    """B's bar under `a_start_bar`."""
    b_hook_bar: int
    """B's hook, where B's own voice takes over."""
    ride_bars: int
    """A's bars from `a_start_bar` to where B's hook lands (`b_hook_bar` in A's count)."""
    fold: float
    stretch: float
    """How much A's voice is sped up (+) or slowed down (-), as a fraction."""
    shift: int
    """Semitones A's voice is moved, chosen by roughness (0: as recorded)."""
    rap: bool
    checks: tuple[str, ...]
    """The interaction checks that passed."""
    a_window: tuple[float, float]
    """A's stem window: start and length in seconds, whole milliseconds."""
    b_window: tuple[float, float]

    @property
    def run_bars(self) -> int:
        return self.a_end_bar - self.a_start_bar


def _ms(value: float) -> float:
    return round(float(value), 3)


def is_rap(song: SongInfo) -> bool:
    """A rapped voice barely carries a key, so it may move further (DJ Earworm's rule)."""
    return song.family == "hiphop"


def _bar_level(song: SongInfo, bar: int) -> float | None:
    return song.vocal_activity_at(bar)


def sung(song: SongInfo, start_bar: int, end_bar: int) -> bool:
    """Whether a run of bars is mostly sung: at least half its bars at `VOCAL_LEVEL`."""
    levels = [_bar_level(song, bar) for bar in range(start_bar, end_bar)]
    known = [level for level in levels if level is not None]
    if not known or len(known) < len(levels):
        return False
    return sum(level >= VOCAL_LEVEL for level in known) * 2 >= len(known)


def hooks(song: SongInfo) -> list[int]:
    """B's hooks: its chorus starts where it sings, or the first sung section when no chorus was
    found. The ride ends on one of these."""
    found = [
        int(section["start_bar"])
        for section in song.sections
        if section["label"] == "chorus"
        and sung(
            song,
            int(section["start_bar"]),
            min(int(section["start_bar"]) + 2, int(section["end_bar"])),
        )
    ]
    if found:
        return found
    for section in song.sections:
        start = int(section["start_bar"])
        if start >= 8 and section["label"] in VOICED_LABELS and sung(song, start, start + 2):
            return [start]
    return []


def _section_starts(song: SongInfo) -> dict[int, dict]:
    return {int(section["start_bar"]): section for section in song.sections}


def _mid_line(song: SongInfo, time: float, pickup: float) -> bool:
    """A line under way at `time`; one that starts within `pickup` seconds before it is a pickup
    into the section, which may ride in."""
    return any(
        line.start + 0.15 < time < line.end - 0.15 and time - line.start > pickup
        for line in song.lines
    )


def _runs(song: SongInfo, end_bar: int, most_bars: int) -> list[int]:
    """Section starts from which whole sung sections of A run to `end_bar`, longest first: the
    first a hook or verse of 8 to 16 bars, the run at most `most_bars` and no shorter than the
    ride allows (`RIDE_GAP_BARS`). Never from or to the middle of a sung line."""
    starts = _section_starts(song)
    ends = {int(section["end_bar"]) for section in song.sections}
    if end_bar not in ends:
        return []
    shortest = max(FIRST_SECTION_BARS[0], most_bars - RIDE_GAP_BARS)
    found: list[int] = []
    for start in sorted(starts):
        run = end_bar - start
        if not shortest <= run <= most_bars:
            continue
        first = starts[start]
        length = int(first["end_bar"]) - start
        if not FIRST_SECTION_BARS[0] <= length <= FIRST_SECTION_BARS[1]:
            continue
        inside = [section for at, section in starts.items() if start <= at < end_bar]
        if any(section["label"] not in VOICED_LABELS for section in inside):
            continue
        if not all(
            sung(song, int(section["start_bar"]), min(int(section["end_bar"]), end_bar))
            for section in inside
        ):
            continue
        if song.vocals_known and (
            _mid_line(song, song.bar_time(start), song.period * 1.05)
            or _mid_line(song, song.bar_time(end_bar), 0.0)
        ):
            continue
        found.append(start)
    return found


def _b_bar(plan_start: int, a_bar: int, b_entry: int, fold: float) -> float:
    return b_entry + (a_bar - plan_start) * fold


def interaction_checks(
    a: SongInfo, b: SongInfo, a_start: int, a_end: int, b_entry: int, b_hook: int, fold: float
) -> tuple[str, ...]:
    """Which of the four interaction checks pass for A's run `a_start`..`a_end` over B's ride
    `b_entry`..`b_hook` (module notes)."""
    passed: list[str] = []
    phrases = a.phrase_starts()
    b_changes = [
        int(section["start_bar"])
        for section in b.sections
        if b_entry < int(section["start_bar"]) < b_hook
    ]
    # each of B's section changes under A's voice, in A's bars (fractions are off A's bar line)
    under_voice = [
        (change - b_entry) / fold + a_start
        for change in b_changes
        if (change - b_entry) / fold + a_start < a_end
    ]

    def on_line(a_bar: float) -> bool:
        whole = round(a_bar)
        # within a beat of A's bar line, and that bar a phrase line of A
        return abs(a_bar - whole) * a.beats_per_bar <= 1.0 and phrases.get(whole, 0.0) >= 0.6

    if under_voice and all(on_line(a_bar) for a_bar in under_voice):
        passed.append("phrases meet")

    # B's fills: the last bar of each of B's sections inside the ride; A leaves room in them
    fills = [change - 1 for change in b_changes if change - 1 > b_entry]
    fills_under_voice = [
        (fill, (fill - b_entry) / fold + a_start)
        for fill in fills
        if (fill - b_entry) / fold + a_start < a_end
    ]
    if fills_under_voice:
        roomy = True
        for _fill, a_bar in fills_under_voice:
            whole = int(np.floor(a_bar))
            if a.vocals_known:
                # the bar's last two beats free of singing
                end = a.bar_time(whole + 1)
                if a.vocal_seconds(end - 2 * a.period, end) > 0.1:
                    roomy = False
            else:
                level = _bar_level(a, whole)
                if level is None or level >= GAP_LEVEL:
                    roomy = False
        if roomy:
            passed.append("room for B's fills")

    energy = b.energy_bars
    if energy is not None and energy.size:
        turned = False
        for a_bar in range(a_start + 1, a_end):
            if phrases.get(a_bar, 0.0) < 0.6:
                continue
            at = _b_bar(a_start, a_bar, b_entry, fold)
            whole = int(round(at))
            if abs(at - whole) > 1e-6 or not 1 <= whole < min(b_hook, energy.size):
                continue
            if abs(float(energy[whole]) - float(energy[whole - 1])) >= ENERGY_TURN:
                turned = True
                break
        if turned:
            passed.append("B turns on A's phrase")

        chorus = [
            int(section["start_bar"])
            for section in a.sections
            if section["label"] == "chorus" and a_start <= int(section["start_bar"]) < a_end
        ]
        if chorus:
            hook = next(s for s in a.sections if int(s["start_bar"]) == chorus[0])
            lo = int(round(_b_bar(a_start, chorus[0], b_entry, fold)))
            hi = int(round(_b_bar(a_start, min(int(hook["end_bar"]), a_end), b_entry, fold)))
            under = energy[max(lo, 0) : min(hi, energy.size)]
            ride = energy[max(b_entry, 0) : min(b_hook, energy.size)]
            if (
                under.size
                and ride.size
                and float(under.mean()) >= float(ride.mean()) - STRONG_SLACK
            ):
                passed.append("A's hook on B's strongest bars")
    return tuple(passed)


def best_shift(a: SongInfo, b: SongInfo, a_bars: tuple[int, int], b_bars: tuple[int, int]) -> int:
    """The semitones to move A's voice by so it sits least roughly on B's bars: whole steps
    within `SUNG_SHIFT` (`RAP_SHIFT` for rap), each one costing `SHIFT_COST`, 0 when the chroma
    isn't known."""
    if a.chroma_bars is None or b.chroma_bars is None:
        return 0
    voice = a.chroma_bars[max(a_bars[0], 0) : a_bars[1]]
    band = b.chroma_bars[max(b_bars[0], 0) : b_bars[1]]
    if voice.size == 0 or band.size == 0:
        return 0
    heard_a, heard_b = voice.mean(axis=0), band.mean(axis=0)
    reach = RAP_SHIFT if is_rap(a) else SUNG_SHIFT
    scored = [
        (
            excess_roughness(np.roll(heard_a, shift), heard_b) + SHIFT_COST * abs(shift),
            abs(shift),
            shift,
        )
        for shift in range(-reach, reach + 1)
    ]
    return min(scored)[2]


def plan(a: SongInfo, b: SongInfo, exit_bar: int, entry_bar: int, bars: int) -> MashupPlan | None:
    """The mashup for the planner's cue pair, or None where none belongs. `exit_bar` is where A's
    voice ends (the end of a whole section of A), `entry_bar` where B's band comes in, and `bars`
    the ride: A's bars from B's entry to B's hook, which must be a hook of B."""
    if a.beats_per_bar != b.beats_per_bar or bars <= 0:
        return None
    fold = fold_ratio(a, b)
    stretch = b.bpm / (a.bpm * fold) - 1.0
    if abs(stretch) > MAX_STRETCH:
        return None
    b_hook = entry_bar + int(round(bars * fold))
    if abs(bars * fold - round(bars * fold)) > 1e-9 or b_hook not in hooks(b):
        return None
    if b_hook >= b.bar_starts.size or exit_bar >= a.bar_starts.size:
        return None
    beat_out = 60.0 / b.bpm * fold
    best: MashupPlan | None = None
    for start in _runs(a, exit_bar, bars):
        run = exit_bar - start
        # the run, the pickup beat before it and the voice's fade after it, as stretched
        if (run * a.beats_per_bar + 2) * max(beat_out, a.period) > MAX_VOICE_SECONDS:
            continue
        if start < 1 or exit_bar + 1 >= a.bar_starts.size:
            continue
        a_from, a_to = a.bar_time(start - 1), a.bar_time(exit_bar + 1)
        if a_to - a_from > A_WINDOW_MOST_S:
            continue
        b_to_bar = min(b_hook + HOOK_TAIL_BARS, b.bar_starts.size - 1)
        b_from, b_to = max(b.bar_time(entry_bar) - B_WINDOW_LEAD_S, 0.0), b.bar_time(b_to_bar)
        if b_to - b_from > B_WINDOW_MOST_S or b_to <= b_from:
            continue
        if not beat_weight_holds(a, b, start, entry_bar, b_hook):
            continue
        checks = interaction_checks(a, b, start, exit_bar, entry_bar, b_hook, fold)
        if len(checks) < MIN_CHECKS:
            continue
        shift = best_shift(a, b, (start, exit_bar), (entry_bar, b_hook))
        found = MashupPlan(
            a_start_bar=start,
            a_end_bar=exit_bar,
            b_entry_bar=entry_bar,
            b_hook_bar=b_hook,
            ride_bars=bars,
            fold=fold,
            stretch=round(stretch, 4),
            shift=shift,
            rap=is_rap(a),
            checks=checks,
            a_window=(_ms(a_from), _ms(a_to - a_from)),
            b_window=(_ms(b_from), _ms(b_to - b_from)),
        )
        # the run that passes the most checks; of those, the longest (the least of B alone)
        if best is None or (len(checks), found.run_bars) > (len(best.checks), best.run_bars):
            best = found
    return best


__all__ = [
    "MashupPlan",
    "beat_weight_holds",
    "best_shift",
    "hooks",
    "interaction_checks",
    "is_rap",
    "plan",
    "sung",
]
