"""Drop lift (`planner.drop_lift`), the second finishing pass (`finish`).

The plan (docs/research/dj-craft-2.md, "Drops and levels"): by default a kill-then-slam. The
playing track's low band is killed from 1 beat to 2 bars before B's drop downbeat and restored on
the 1 with a 7 ms ramp. Any lift is at most min(2 dB, headroom - 1), where headroom is -1.1 dB
less the song's peak plus its gain, skipped where `sub_bass_bars` is high, and eases to exactly 1.0
before the clip ends. At most 1 drop in 4, tied to `planner.moments`; the pass records
`techniques.KILL_SLAM` in `meta["techniques"]` so the technique ledger can space it, and reads the
mix so far from `finish.mix()`. Curves only (multiplied with `render.script.product`), so both
engines play it the same.

Its lane writes `apply`; as written here it leaves the script as it is.
"""

from __future__ import annotations

from selecta.analysis.song import SongInfo
from selecta.render.script import TransitionScript


def apply(script: TransitionScript, a: SongInfo, b: SongInfo) -> TransitionScript:
    """`script` with the low end killed before B's drop and slammed back on its downbeat."""
    return script


__all__ = ["apply"]
