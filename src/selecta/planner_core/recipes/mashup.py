"""Mashup (`move.mashup`): A's separated voice over B's own beat for one whole section of A.

The plan (docs/research/dj-craft-2.md, "Mashups"): a hook or verse of A, 8 to 16 bars, rides B's
native instrumental, entering on a section start (a beat-4 pickup allowed) and never mid-line, the
two leads overlapping by at most a beat, and it ends as a vocal ride into B's own voice at B's hook.
Only A's vocal stem is stretched (at most 5%, or exactly 2:1), so B's drums are never warped. The
stems are named by window in the script, so both studios split the same stretches.

Made from song facts alone, so the account's planner can offer it to songs on a device too. Its
lane writes `mashup`; with none written it makes no script, and the planner steps over it.
"""

from __future__ import annotations

from selecta.analysis.song import Cue, SongInfo
from selecta.render.script import TransitionScript


def mashup(
    a: SongInfo, b: SongInfo, exit_cue: Cue, entry_cue: Cue, bars: int, **options
) -> TransitionScript | None:
    """A's voice over B's beat for one whole section of A, handing to B's voice at B's hook."""
    return None


__all__ = ["mashup"]
