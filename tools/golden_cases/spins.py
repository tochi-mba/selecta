"""Device-render golden cases: backspin, reverse swell, the browser key move and vinyl brake,
lane L6; cases `backspin`, `reverse-reverb`, `vinyl-brake` (family a: nothing is stretched, so
the browser matches Python sample for sample) and `key-move` (family b, perceptual: the Desktop
moves the key with Rubber Band, the browser with Signalsmith Stretch).

Effects named in the script's `fx` (`render.script.EFFECTS`), rendered at parity by dsp.py and
the browser's effects.ts. Made with each move's flag on, inside `flags.bound`, so the rest of the
run is untouched. The module notes are in golden_cases/__init__.py.
"""

from __future__ import annotations

import dataclasses

from selecta import flags
from selecta.planner_core.recipes.blend import bass_swap_blend
from selecta.planner_core.recipes.exits import vinyl_brake
from selecta.planner_core.recipes.key_move import key_moved
from selecta.planner_core.recipes.spins import backspin, reverse_reverb


def songs(kit) -> list[dict]:
    """The core five serve every case here; this lane adds none."""
    return []


def cases(kit, by_name: dict[str, dict]) -> list[dict]:
    """This lane's cases."""
    song_info, cue = kit.song_info, kit.cue
    a = song_info(by_name["a124"], -13.0, -3.0)
    b = song_info(by_name["b124"], -15.5, -4.0)
    # a genre family crossed with the same audio, as a backspin needs at one tempo
    crossed = dataclasses.replace(b, family="hiphop")
    b126 = song_info(by_name["b126"], -15.5, -4.0)
    with flags.bound({"move.backspin": True, "move.reverse_reverb": True}):
        spun = backspin(a, crossed, cue(a, 20), cue(crossed, 4))
        swelled = reverse_reverb(a, b, cue(a, 20), cue(b, 4))
    braked = vinyl_brake(a, b, cue(a, 20), cue(b, 4))
    blend = bass_swap_blend(a, b126, cue(a, 20), cue(b126, 4), bars=8)
    moved = key_moved(blend, a, b126, 2) if blend is not None else None
    found = []
    for family, name, script in (
        ("a", "backspin", spun),
        ("a", "reverse-reverb", swelled),
        ("a", "vinyl-brake", braked),
        ("b", "key-move", moved),
    ):
        assert script is not None, name
        found.append({"family": family, "name": name, "script": script, "spans": None})
    return found
