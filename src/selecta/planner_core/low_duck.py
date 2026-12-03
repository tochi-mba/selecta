"""Kick-keyed low duck (`render.low_duck`), the last finishing pass (`finish`).

The plan (docs/research/dj-craft-2.md, "Low-end ducking"): through the overlap, A's band below
200 Hz dips on each of B's kicks. The pass predicts B's kick hits from its beats and
`pattern_bars` and sets `Part.low_duck` on A (`render.script.LowDuck`: depth 3.5 dB and never
over 6, a 1-bar ramp in and out, a 45 ms hold, a 1/16-note release, 2 ms of lead); each engine
snaps every hit to the strongest low-band rise in B within 15 ms, so both engines agree. Where the
beats sit more than 2 ms apart after the nudge, the duck becomes a hard swap on the downbeat. With
the duck on, a swap may widen to 1 or 2 bars. The script then lists "low_duck" in
`meta["requires"]` (`render.script.require`).

Its lane writes `apply`; as written here it leaves the script as it is.
"""

from __future__ import annotations

from selecta.analysis.song import SongInfo
from selecta.render.script import TransitionScript


def apply(script: TransitionScript, a: SongInfo, b: SongInfo) -> TransitionScript:
    """`script` with A's low end ducked under each of B's kicks through the overlap."""
    return script


__all__ = ["apply"]
