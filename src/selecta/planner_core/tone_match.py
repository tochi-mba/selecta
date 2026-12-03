"""Tone match (`render.tone_match`), the first finishing pass (`finish`).

The plan (docs/research/dj-craft-2.md, "Tone matching"): A's last 4 to 8 bars against B's first 4
to 8 from the per-bar tone facts (`tone_low_bars`, `tone_high_bars`: dB below 200 Hz and from 2.5
to 11 kHz, each against 200 Hz to 2.5 kHz). The correction is half the difference, held within -3
and +1.5 dB (cuts preferred, a boost only with headroom), multiplied into B's low and high curves
through the overlap (`render.script.product`, never replacing what the recipe drew), and eased
back by at most 0.5 dB a bar to exactly 1.0 one beat before the clip ends. Clips are never made
longer.

Its lane writes `apply`; as written here it leaves the script as it is.
"""

from __future__ import annotations

from selecta.analysis.song import SongInfo
from selecta.render.script import TransitionScript


def apply(script: TransitionScript, a: SongInfo, b: SongInfo) -> TransitionScript:
    """`script` with B's tone eased toward A's through the overlap."""
    return script


__all__ = ["apply"]
