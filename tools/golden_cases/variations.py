"""Device-render golden cases: the two move variations that need the engines' own sound, lane
L7; cases `backspin-drag` and `vinyl-brake-hand` (family a: nothing is stretched, so the browser
matches Python sample for sample).

A backspin dragged to a stop by hand before the throw (`dsp.backspin`'s `drag`, `vary.backspin`)
and a vinyl brake stopped evenly by hand, closing darker (`dsp.vinyl_brake`'s `power` and
`floor`, `vary.vinyl_brake`). Every other variation only sets curves, sweeps, echo, wash and
parts that the other lanes' cases already hold both engines to. The scripts are today's backspin
and brake with the variation's settings written in, so a change to how variations are chosen
never moves these fixtures. The module notes are in golden_cases/__init__.py.
"""

from __future__ import annotations

import dataclasses

from selecta import flags
from selecta.planner_core.recipes.exits import vinyl_brake
from selecta.planner_core.recipes.spins import backspin
from selecta.render.script import FX_KEY, require, sweep

DRAG = 0.3
HAND = {"power": 1.0, "floor": 0.04}
DARK_HZ = 500.0


def songs(kit) -> list[dict]:
    """The core five serve every case here; this lane adds none."""
    return []


def cases(kit, by_name: dict[str, dict]) -> list[dict]:
    """This lane's cases."""
    song_info, cue = kit.song_info, kit.cue
    a = song_info(by_name["a124"], -13.0, -3.0)
    b = song_info(by_name["b124"], -15.5, -4.0)
    crossed = dataclasses.replace(b, family="hiphop")
    with flags.bound({"move.backspin": True}):
        spun = backspin(a, crossed, cue(a, 20), cue(crossed, 4))
    assert spun is not None
    spin = {**spun.meta[FX_KEY]["backspin"], "drag": DRAG}
    dragged = require(
        dataclasses.replace(spun, meta={**spun.meta, FX_KEY: {"backspin": spin}}), "spin_drag"
    )
    braked = vinyl_brake(a, b, cue(a, 20), cue(b, 4))
    assert braked is not None
    brake = {**braked.meta[FX_KEY]["vinyl_brake"], **HAND}
    darker = dataclasses.replace(
        braked.a, lowpass=sweep(brake["start"], brake["end"], 14000.0, DARK_HZ, steps=16)
    )
    by_hand = require(
        dataclasses.replace(braked, a=darker, meta={**braked.meta, FX_KEY: {"vinyl_brake": brake}}),
        "brake_curve",
    )
    return [
        {"family": "a", "name": "backspin-drag", "script": dragged, "spans": None},
        {"family": "a", "name": "vinyl-brake-hand", "script": by_hand, "spans": None},
    ]
