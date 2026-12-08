"""Which recipes and lengths the planner tries for a pair of songs (see
`choose.enumerate_candidates`).
"""

from __future__ import annotations

from collections.abc import Set

from selecta.analysis.song import SongInfo
from selecta.planner_core.fit import Gates
from selecta.planner_core.recipes import Recipe


def recipe_tried(
    recipe: Recipe, a: SongInfo, style: str | None, avoid: Set[str], smart: bool, gates: Gates,
    blend_gap: float, full_grid: bool,
) -> bool:
    """Whether `enumerate_candidates` tries this recipe at all for this pair."""
    if style and recipe.name != style:
        return False
    if style is None and recipe.name in avoid:
        return False
    # Under smart routing, unlock tempo_ramp automatically in the 4.5%..8.5% tempo dead zone
    # when tempo_bridge can't carry it (e.g. vocals unknown without vocal_bars).
    ramp_unlocked = (
        smart and recipe.name == "tempo_ramp" and gates.tempo < blend_gap <= 0.085 and full_grid
    )
    if recipe.on_request and recipe.name != style and not ramp_unlocked:
        return False
    return not (recipe.needs_vocal_info and not a.vocals_known)


def beatmatch_fits(
    recipe: Recipe, bars: int, gap: float, blend_gap: float, can_beatmatch: bool, smart: bool,
    gates: Gates, full_grid: bool,
) -> bool:
    """Whether a beatmatched recipe can run over `bars` at this tempo gap and grid confidence."""
    effective = gap if recipe.max_gap is not None else blend_gap
    max_allowed_gap = recipe.max_gap or (0.055 if smart else gates.tempo)
    if not can_beatmatch or effective > max_allowed_gap:
        return False
    # Moderate-confidence syncopated grids (0.62..0.80) cap at 8 bars so kick tightening
    # can lock cleanly without long-horizon drift.
    return not (smart and not full_grid and bars > 8)
