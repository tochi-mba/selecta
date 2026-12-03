"""Exits made from the song's own audio: the backspin (`move.backspin`) and the reverse swell
(`move.reverse_reverb`).

The plan (docs/research/dj-craft-2.md, "Creative exits"):

- Backspin: A read backwards for 1 to 4 beats from beat 4 of a phrase end, with a low-pass sweep
  against aliasing, and B on the next 1. Only for a tempo gap of 8% or more or a change of genre,
  and at most once an hour (`techniques.MIN_SECONDS_APART`).
- Reverse swell: B's first beat reversed through a room (`dsp.reverb_tail`), reversed back,
  high-passed, ending exactly on B's landing, its tail under 2 seconds. Keyed on B's first
  downbeat, so it needs no lyrics.

Each names its effect in the script's `meta["fx"]` and `meta["requires"]` (`render.script`), so a
reader or engine that can't play it refuses the script instead of dropping the effect. Its lane
writes both; with none written they make no script, and the planner steps over them.
"""

from __future__ import annotations

from selecta.analysis.song import Cue, SongInfo
from selecta.render.script import TransitionScript


def backspin(
    a: SongInfo, b: SongInfo, exit_cue: Cue, entry_cue: Cue, bars: int, **options
) -> TransitionScript | None:
    """A spun backwards from beat 4 of its phrase end, then B on the next downbeat."""
    return None


def reverse_reverb(
    a: SongInfo, b: SongInfo, exit_cue: Cue, entry_cue: Cue, bars: int, **options
) -> TransitionScript | None:
    """B's first beat swelling in backwards out of a room, ending on B's landing."""
    return None


__all__ = ["backspin", "reverse_reverb"]
