"""What a member's answers on Harmonic matches tell the planner
(`cloud.harmonic_answers_shape_mixes`).

Harmonic matches offers two songs whose chords line up for a run of bars (eight), sometimes only
once the second is moved some semitones (`discovery.sweep_many`), and asks whether the member
hears it. Their answer is kept on the link (`seam_book.status`, approved or rejected). The
Desktop keeps the same answer and nothing in its planner reads it (to-do T-20261130-1c6a). In
Cloud it shapes the account's mixes:

- **Yes** pulls the two songs towards each other when a mix is ordered (`CHORDS_PULL`, as far as a
  shared phrase pulls in most mixes, `beam.LINK_BONUS`), either way round. It is a head start
  among the songs already chosen for the mix, never a song added to one, and everything else the
  planner weighs (the energy shape, tempo, how the hand-over will sound) still has its say.
- When their chords line up as recorded (nothing to move) and their bars are the same length, the
  transition chooser is also offered the blend that lays the outgoing song's shared bars over the
  incoming song's (`lined_cues`), and puts it ahead (`LINED_UP_BONUS`). The audition offers the
  member exactly that overlap ("both at once") before they answer, so it may overlap where the
  chooser would otherwise keep a blend to the outro for want of lyrics. A pair whose chords only
  meet once one song is moved gets the pull and not this blend: nothing in a SelectaDJ mix moves
  a song's pitch (to-do T-20261130-c85f).
- **No** takes away the credit two songs get for their keys when a mix is ordered
  (`beam._quick_score`), so they are never put next to each other for harmony. Tempo, energy and
  sound can still put them there.

Every option between two songs the member said yes to carries `CONFIRMED` among its reasons, which
the seam inspector's "Why this transition?" shows, and the order's step says it too.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace

from selecta.analysis.song import Cue, SongInfo
from selecta.planner_core.fit import fold_ratio

CHORDS_PULL = 0.25
"""How far a yes pulls two songs together in a mix's order: a shared phrase's pull."""
LINED_UP_BONUS = 0.25
"""How far ahead the blend on the shared chords starts. The member heard that very overlap and said
yes, which is worth more than a preferred move's 0.12 (`choose.enumerate_candidates`): on the
planning tests' songs it puts that blend first, ahead of the pair's own best blend (0.86 against
0.70 before it). The render's checks still decide, and the repair rule moves on if it fails."""
CONFIRMED = "you said their chords line up"
LINED_UP = "they overlap on the chords they share"
SHARED = "shared chords"
"""The cue kind of a shared-chords exit or entry, so the option reads "shared chords into shared
chords"."""
CUE_QUALITY = 0.6
"""A shared-chords cue is as good a place as a phrase line (`SongInfo._exit_cues_after`)."""
MIN_PLAYED = 60.0
"""The outgoing song plays at least this long first, as `SongInfo.exit_cues` asks."""
MIN_LEFT = 60.0
"""The incoming song has at least this long left, as `SongInfo.entry_cues` asks."""
LENGTHS = (1, 2, 4)
"""Overlaps this many times the shared bars long; the shared bars are always the last of them."""


@dataclass(frozen=True)
class Lined:
    """The bars two songs share, one way round: where they start in the outgoing song and in the
    incoming one, how many there are, and how far the incoming song would move to meet the
    outgoing one (0: they line up as recorded). `overlap` is False when the outgoing song may not
    leave that early in this mix."""

    out_bar: int
    in_bar: int
    bars: int
    semitones: int
    overlap: bool = True

    @property
    def can_overlap(self) -> bool:
        return self.overlap and self.semitones == 0 and self.bars > 0

    def as_list(self) -> list[int]:
        """For a hosted seam's mix context (`hosted_brain.pair_preferences`)."""
        return [self.out_bar, self.in_bar, self.bars, self.semitones]

    @classmethod
    def from_list(cls, value: object) -> Lined | None:
        """What `as_list` gave, or None for anything else."""
        if not isinstance(value, list | tuple) or len(value) != 4:
            return None
        if not all(isinstance(part, int) and not isinstance(part, bool) for part in value):
            return None
        out_bar, in_bar, bars, semitones = value
        if out_bar < 0 or in_bar < 0 or not 0 < bars <= 64 or not -12 < semitones < 12:
            return None
        return cls(out_bar, in_bar, bars, semitones)


def signed(shift: int) -> int:
    """A transposition as the fewest semitones up or down, as the audition plays it
    (`discovery.hearing.make_audition`)."""
    shift = int(shift) % 12
    return shift - 12 if shift > 6 else shift


def lined_from(payload: Mapping, outgoing_is_a: bool) -> Lined | None:
    """A link's payload (song A's bars, song B's, and how far B was moved to meet A) for the way
    round a mix plays them. None when the payload doesn't say where the bars are."""
    try:
        a_bar, b_bar, bars = int(payload["a_bar"]), int(payload["b_bar"]), int(payload["bars"])
        shift = signed(int(payload.get("transpose") or 0))
    except (KeyError, TypeError, ValueError):
        return None
    if bars <= 0 or a_bar < 0 or b_bar < 0:
        return None
    if outgoing_is_a:
        return Lined(a_bar, b_bar, bars, shift)
    return Lined(b_bar, a_bar, bars, -shift)


def leaving_after(lined: Lined | None, a: SongInfo, leave_after: float | None) -> Lined | None:
    """`lined`, without its overlap when A's shared bars end before A may leave (the seam request's
    `leave_after`, so a hand-over never starts before the one into A has finished)."""
    if lined is None or leave_after is None:
        return lined
    if a.bar_time(lined.out_bar + lined.bars) >= leave_after:
        return lined
    return replace(lined, overlap=False)


def _same_bars(a: SongInfo, b: SongInfo) -> bool:
    """Chords were compared bar for bar, so they only line up in a blend whose bars are the same
    length in both songs: not across half or double time."""
    return a.beats_per_bar == b.beats_per_bar and fold_ratio(a, b) == 1.0


def lined_cues(a: SongInfo, b: SongInfo, lined: Lined | None) -> tuple[list[Cue], list[Cue]]:
    """The exit from A and the entries into B that lay A's shared bars over B's: A leaves where
    its shared bars end, and B comes in early enough that its shared bars are the last of an
    overlap one, two or four times as long. Nothing when they can't overlap, when A would leave
    before it has played a minute or mid-line, or when B would come in mid-line or with under a
    minute left."""
    if lined is None or not lined.can_overlap or not _same_bars(a, b):
        return [], []
    exit_bar = lined.out_bar + lined.bars
    a_times, b_times = a.bar_times, b.bar_times
    if exit_bar >= a_times.size or lined.in_bar + lined.bars > b_times.size:
        return [], []
    leave = float(a_times[exit_bar])
    if leave < MIN_PLAYED or a.duration - leave < 2.0 or (a.vocals_known and a.mid_line(leave)):
        return [], []
    entries: list[Cue] = []
    for times in LENGTHS:
        bar = lined.in_bar - lined.bars * (times - 1)
        if bar < 0:
            break
        start = float(b_times[bar])
        if b.duration - start < MIN_LEFT or (b.vocals_known and b.mid_line(start)):
            continue
        free = b.bars_in(b.vocal_free_after(start))
        entries.append(Cue(bar, start, SHARED, CUE_QUALITY, free))
    if not entries:
        return [], []
    free = a.bars_in(a.vocal_free_after(leave))
    return [Cue(exit_bar, leave, SHARED, CUE_QUALITY, free)], entries


def told(reasons: tuple[str, ...], lined_up: bool, exit_cue: Cue, entry_cue: Cue) -> tuple:
    """An option's reasons between two songs the member said yes to: that first, then the
    option's own, then that it overlaps on their shared chords where it does, unless its cues
    already say so ("shared chords into shared chords")."""
    if lined_up and not exit_cue.kind == entry_cue.kind == SHARED:
        return (CONFIRMED, *reasons, LINED_UP)
    return (CONFIRMED, *reasons)


def on_the_chords(
    lined: Lined | None,
    a: SongInfo,
    b: SongInfo,
    beatmatched: bool,
    own_room: bool,
    exit_cue: Cue,
    entry_cue: Cue,
    bars: int,
) -> bool:
    """Whether this blend lays A's shared bars over B's: A leaves where its shared bars end and
    B's shared bars are the overlap's last. Only a blend over the songs' own bars (`own_room`
    False: no loop or made room) can."""
    if lined is None or not lined.can_overlap or not beatmatched or own_room:
        return False
    if bars < lined.bars or bars % lined.bars or not _same_bars(a, b):
        return False
    return (
        exit_cue.bar == lined.out_bar + lined.bars
        and entry_cue.bar == lined.in_bar - (bars - lined.bars)
    )


__all__ = [
    "CHORDS_PULL",
    "CONFIRMED",
    "LINED_UP",
    "LINED_UP_BONUS",
    "Lined",
    "leaving_after",
    "lined_cues",
    "lined_from",
    "on_the_chords",
    "signed",
    "told",
]
