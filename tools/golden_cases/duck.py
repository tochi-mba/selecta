"""Device-render golden cases: kick ducking (`render.low_duck`), lane L3.

- `low-duck`: the 8-bar bass swap blend with the duck on. Shaping widens the swap to a bar, the
  finishing pass ducks A's low band under B's predicted kicks, and both engines snap each kick to
  the same low-band rise, so the case matches sample for sample (family a).
- `low-duck-swap`: the same blend with B's grid 30 ms off its audio, past what the pocket nudge
  can reach, so the kicks can't be lined up and both engines trade the low end outright on B's
  downbeat instead (family a).

B's drum pattern (`pattern_bars`) is written from the kicks and hats the synthetic song plays, as
analysis would read them, since the generator's songs carry no pattern of their own.
"""

from __future__ import annotations

import dataclasses

import numpy as np

from selecta import flags
from selecta.planner_core.finish import finish
from selecta.planner_core.recipes.blend import bass_swap_blend

STEPS = 16


def songs(kit) -> list[dict]:
    """No songs of its own: the core five serve."""
    return []


def _with_pattern(info, kicks: list[float], hats: list[float]):
    """`info` with a drum pattern of these kicks and hats (beat offsets in the bar) in every bar:
    the low band's steps then the high band's, each bar's strongest step 1."""
    row = np.zeros(2 * STEPS, dtype=np.float32)
    for beat in kicks:
        row[int(round(beat * STEPS / 4))] = 1.0
    for beat in hats:
        row[STEPS + int(round(beat * STEPS / 4))] = 1.0
    bars = info.bar_starts.size
    return dataclasses.replace(info, pattern_bars=np.tile(row, (bars, 1)))


def _ducked(kit, a, b):
    with flags.bound({"render.low_duck": True}):
        script = finish(bass_swap_blend(a, b, kit.cue(a, 20), kit.cue(b, 4), bars=8), a, b)
    assert script is not None and script.a.low_duck is not None
    return script


def cases(kit, by_name: dict[str, dict]) -> list[dict]:
    """The duck where the kicks line up, and the outright swap where they can't."""
    song_info = kit.song_info
    a = song_info(by_name["a124"], -13.0, -3.0)
    kicks, hats = [0, 1.5, 2], kit.EIGHTHS
    b = _with_pattern(song_info(by_name["b124"], -15.5, -4.0), kicks, hats)
    b_off = _with_pattern(song_info(by_name["b124"], -15.5, -4.0, beat_shift=-0.03), kicks, hats)
    out = []
    for name, b_song in (("low-duck", b), ("low-duck-swap", b_off)):
        script = _ducked(kit, a, b_song)
        a_in = float(script.a.warp.source_at(script.overlap[0]))
        b_in = float(script.b.warp.source_at(script.overlap[0]))
        spans = {"a": [(a_in + 1.0, a_in + 6.0)], "b": [(b_in + 4.0, b_in + 9.0)]}
        out.append({"family": "a", "name": name, "script": script, "spans": spans})
    return out
