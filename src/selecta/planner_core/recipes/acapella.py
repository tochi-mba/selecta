"""Vocals out (`move.acapella_out`): A drops to its own voice alone, then B slams in on the one.

The plan (docs/research/dj-craft-2.md, "Creative exits"): A's vocal stem alone for 1 or 2 bars
(at most 4 seconds), ending on A's phrase end, and B lands full on its next downbeat. It plays from
the same named stem window as the mashup, so both studios split the same stretch.

Its lane writes `acapella_out`; with none written it makes no script, and the planner steps over
it.
"""

from __future__ import annotations

from selecta.analysis.song import Cue, SongInfo
from selecta.render.script import TransitionScript


def acapella_out(
    a: SongInfo, b: SongInfo, exit_cue: Cue, entry_cue: Cue, bars: int, **options
) -> TransitionScript | None:
    """A's voice alone to the end of its phrase, then B in full on the one."""
    return None


__all__ = ["acapella_out"]
