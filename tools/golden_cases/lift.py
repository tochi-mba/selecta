"""Device-render golden cases: Drop lift (`planner.drop_lift`), lane L4; case `kill-slam-lift`.

The core blend (A's bar 20 against B's bar 4, eight bars) made with the drop lift on, B's facts
naming a drop on its bar 12, where the overlap ends: B's low band is killed for its last intro bar
and slammed back on the drop, raised 2 dB within B's headroom, and eased back to exactly 1.0 before
the clip ends. Curves only, so the case checks what the engines share with every other script:
the limiter acting only where the clip mixes (audit C12). A's facts are a dynamic song's, held at
a -1 dBFS sample peak with its true peak over the -1.1 dBTP ceiling, so the clip's opening bar,
A alone, has to come out exactly as A plays while the overlap is held to the ceiling.

Loaded by path from the generator (`golden_cases/__init__.py`): imports are from `selecta` only.
"""

from __future__ import annotations

import numpy as np

from selecta import flags
from selecta.planner_core.finish import finish
from selecta.planner_core.recipes.blend import bass_swap_blend

DROP_BAR = 12
"""B's drop: the bar its eight-bar overlap with A ends on."""
A_FACTS = (-16.0, -1.98)
"""A's loudness and sample peak: its real peak (-1.98 dBFS, true peak -1.65 dBTP), so it plays
at +0.98 dB, a -1 dBFS sample peak with a true peak over the clip limiter's ceiling."""
B_FACTS = (-12.0, -3.05)
"""B's: a loud master turned down 2 dB, leaving 3.95 dB of headroom for the lift."""


def songs(kit) -> list[dict]:
    """Synthetic songs this lane adds after the core five: none, it reuses a124 and b124."""
    return []


def _with_drop(song, bar: int):
    """`song` with facts naming a drop on `bar`: an intro up to it, then a louder chorus with its
    bass back (`SongInfo.drop_start_bars`)."""
    bars = song.bar_starts.size
    song.sections = [
        {"start_bar": 0, "end_bar": bar, "label": "intro"},
        {"start_bar": bar, "end_bar": bars, "label": "chorus"},
    ]
    song.energy_bars = np.where(np.arange(bars) < bar, 0.45, 0.75)
    song.low_share_bars = np.where(np.arange(bars) < bar, 0.22, 0.38)
    song._drops = None
    return song


def cases(kit, by_name: dict[str, dict]) -> list[dict]:
    """The kill-slam with its lift, on the core blend."""
    a = kit.song_info(by_name["a124"], *A_FACTS)
    b = _with_drop(kit.song_info(by_name["b124"], *B_FACTS), DROP_BAR)
    with flags.bound({"planner.drop_lift": True}):
        script = finish(bass_swap_blend(a, b, kit.cue(a, 20), kit.cue(b, 4), bars=8), a, b)
    assert script is not None and "kill_slam" in script.meta.get("techniques", ()), script
    a_in = float(script.a.warp.source_at(script.overlap[0]))
    b_in = float(script.b.warp.source_at(script.overlap[0]))
    spans = {"a": [(a_in + 1.0, a_in + 6.0)], "b": [(b_in + 4.0, b_in + 9.0)]}
    return [{"family": "a", "name": "kill-slam-lift", "script": script, "spans": spans}]
