"""Device-render golden cases: Tone match (`render.tone_match`), lane L5.

B's bass and treble eased toward A's through the overlap and back to its own one beat before the
clip ends (`planner_core.tone_match`). The pass only multiplies B's low and high curves, so the
case holds both engines to the same eased band gains: `tone-match`, the core eight-bar bass swap
between A and B, with tone facts that put B 6 dB heavier in the bass and 5 dB brighter than A
(a 3 dB and a 2.5 dB cut, eased back at most half a dB a bar).
"""

from __future__ import annotations

from dataclasses import replace

import numpy as np

from selecta import flags
from selecta.planner_core.finish import finish
from selecta.planner_core.recipes.blend import bass_swap_blend

A_TONE = (4.0, -18.0)
B_TONE = (10.0, -13.0)
"""Bass and treble against the middle in dB, every bar: B is boomier and brighter than A."""


def songs(kit) -> list[dict]:
    """The core songs serve; this lane adds none."""
    return []


def _toned(song, tone: tuple[float, float]):
    bars = song.bar_starts.size
    return replace(
        song,
        tone_low_bars=np.full(bars, tone[0], dtype=np.float32),
        tone_high_bars=np.full(bars, tone[1], dtype=np.float32),
        rms_db_bars=np.full(bars, -12.0, dtype=np.float32),
    )


def cases(kit, by_name: dict[str, dict]) -> list[dict]:
    """`tone-match`: the core eight-bar bass swap with the tone match on."""
    song_info, cue = kit.song_info, kit.cue
    a = _toned(song_info(by_name["a124"], -13.0, -3.0), A_TONE)
    b = _toned(song_info(by_name["b124"], -15.5, -4.0), B_TONE)
    with flags.bound({"render.tone_match": True}):
        script = finish(bass_swap_blend(a, b, cue(a, 20), cue(b, 4), bars=8), a, b)
    assert script is not None and "tone_match" in script.meta, "tone-match"
    a_in = float(script.a.warp.source_at(script.overlap[0]))
    b_in = float(script.b.warp.source_at(script.overlap[0]))
    spans = {"a": [(a_in + 1.0, a_in + 6.0)], "b": [(b_in + 4.0, b_in + 9.0)]}
    return [{"family": "a", "name": "tone-match", "script": script, "spans": spans}]
