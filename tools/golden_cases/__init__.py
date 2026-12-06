"""The device-render golden cases (tools/device_render_golden.py), one module per lane.

`core` holds the cases the fixtures have always had. Each DJ craft lane adds its own in its own
module, so no two lanes edit one file:

- `mashup`: mashup and vocals out (`move.mashup`, `move.acapella_out`)
- `edits`: song edits (`planner.song_edits`)
- `duck`: kick ducking (`render.low_duck`), case `low-duck`
- `lift`: drop lift (`planner.drop_lift`), case `kill-slam-lift`
- `tone`: tone match (`render.tone_match`)
- `spins`: backspin, reverse swell, the browser key move and vinyl brake (`move.backspin`,
  `move.reverse_reverb`), cases `backspin`, `reverse-reverb`, `key-move`, `vinyl-brake`
- `variations`: a backspin dragged by hand and a brake stopped by hand (`vary.backspin`,
  `vary.vinyl_brake`), cases `backspin-drag`, `vinyl-brake-hand`
- `long_blend`: a 32-bar blend stretching over a minute of B, past WSOLA's window
  (T-20261204-c3e4), case `long-blend-126`

Every module has `songs(kit)`, the synthetic songs it adds after the core five (each with a new
`id` and `name`; a case finds them in `by_name` under their name), and `cases(kit, by_name)`, its
cases as `{"family", "name", "script", "spans"}`. `kit` is the generator itself: `_song`,
`song_info`, `cue`, the grooves (`FOUR`, `OFFBEATS`, `EIGHTHS`) and keys (`A_MINOR`, `C_MAJOR`).
A script made with a craft flag on is made inside `flags.bound({...})`, so the rest of the run is
untouched. Loaded by path from the generator (`_case_modules`), so imports here are relative.
"""

from __future__ import annotations

from . import core, duck, edits, lift, long_blend, mashup, spins, tone, variations

LANES = (core, mashup, edits, duck, lift, tone, spins, variations, long_blend)
"""In the order their cases are written: core first, so its fixtures keep their place."""


def songs(kit) -> list[dict]:
    """Every song the lanes add, after the core five."""
    return [song for lane in LANES for song in lane.songs(kit)]


def cases(kit, by_name: dict[str, dict]) -> list[dict]:
    """Every case: core, then each lane's."""
    return [case for lane in LANES for case in lane.cases(kit, by_name)]
