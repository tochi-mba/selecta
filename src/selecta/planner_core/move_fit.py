"""How much the planner wants each move for a pair, apart from where it goes: the move's own fit,
its bonus for the musical moment, and the variety a mix keeps (`choose._score` and
`choose.enumerate_candidates` read these). Moved out of `planner_core.choose` unchanged, so a new
move's fit is written here or on its own recipe (`Recipe.fit`, `Recipe.bonus`) without touching the
scoring itself. The variety step asks the technique ledger (`techniques`) too.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING

from selecta.analysis.song import Cue, SongInfo
from selecta.planner_core import techniques
from selecta.planner_core.recipes import Recipe

if TYPE_CHECKING:
    from selecta.planner_core.playbooks import Playbook

# Moves that make their own room, waiting on the owner's ears: each sits below a natural
# 8-bar blend (0.95 within 3 percent tempo, where every loop is). The loop's fit also keeps it
# above every tempo-free move's own fit (0.62 to 0.79 since 9896ef60); the bridge's no longer
# does, so a rule keeps it ahead of them (`choose._bridge_first`). Provisional until rated.
LOOP_ROOM_FIT = 0.85
TEMPO_BRIDGE_FIT = 0.6
RAP_BLEND_COST = 0.3


_MOVE_FAMILY: dict[str, str] = {
    "bass_swap_blend": "blend",
    "filter_sweep": "blend",
    "loop_room": "blend",
    "tempo_bridge": "blend",
    "tempo_ramp": "blend",
    "double_drop": "energy",
    "drop_swap": "energy",
    "hp_tension_cut": "energy",
    "loop_roll_build": "energy",
    "echo_out": "tail",
    "delay_throw": "tail",
    "reverb_wash": "tail",
    "vinyl_brake": "tail",
    "cut_on_one": "cut",
    # the DJ craft moves (docs/research/dj-craft-2.md): a mashup rides like a blend, the voice
    # left alone and the backspin end A like the other exits, and the reverse swell is a riser
    "mashup": "blend",
    "acapella_out": "tail",
    "backspin": "tail",
    "reverse_reverb": "energy",
}


def _variety_delta(
    name: str,
    used: Mapping[str, int],
    recent: Sequence[str],
) -> float:
    """Keep a mix sounding like a creative DJ: penalize exact repeats, cool down the move just
    played, discourage repeat dry cuts, and balance across move families (blend, energy, tail)
    once two seams are in."""
    if not used and not recent:
        return 0.0
    delta = 0.0
    prior = int(used.get(name, 0))
    if prior > 0:
        decay = 0.22 if name == "cut_on_one" else 0.11
        delta -= min(prior, 4) * decay
    if recent:
        if recent[-1] == name:
            delta -= 0.24 if name == "cut_on_one" else 0.12
        elif name in recent[-3:-1]:
            delta -= 0.10 if name == "cut_on_one" else 0.05
    total_used = sum(int(v) for v in used.values()) if used else len(recent)
    family = _MOVE_FAMILY.get(name)
    if family and total_used >= 2:
        family_count = sum(
            int(count) for move, count in used.items() if _MOVE_FAMILY.get(move) == family
        )
        if not used and recent:
            family_count = sum(1 for move in recent if _MOVE_FAMILY.get(move) == family)
        if family_count >= 2:
            delta -= 0.06
        elif family_count == 0 and name != "cut_on_one":
            delta += 0.06
    # the technique ledger: a trick the crowd notices keeps its distance (`techniques`)
    delta -= techniques.penalty(name, recent)
    return delta


def stale(name: str, recent: Sequence[str]) -> bool:
    """Whether `name` as the next move would repeat the move just played, or break a rule of the
    technique ledger (`techniques.breaks`)."""
    return bool(recent and recent[-1] == name) or bool(techniques.breaks(name, recent))


def _fresh_first(names: Sequence[str], recent: Sequence[str]) -> list[str]:
    """`names` in their own order, the moves that would be stale here (`stale`) after the rest;
    a cut stays last, the move that is always there."""
    order = sorted(names, key=lambda name: (name == "cut_on_one", stale(name, recent)))
    return list(order)


def _style_fit(recipe: Recipe, a: SongInfo, b: SongInfo, bars: int, gap: float) -> float:
    """How much to want each move. Beatmatched blends anchor close-tempo pairs when fresh,
    while creative energy and tail moves score high enough on their signature musical moments
    (energy lifts, tempo/genre jumps, vocal endings, cooldowns) to rotate naturally through a
    set. A recipe that knows its own fit says so (`Recipe.fit`)."""
    if recipe.fit is not None:
        return recipe.fit(a, b, bars, gap)
    rap = a.family == "hiphop" and b.family == "hiphop"
    if recipe.name == "loop_room":
        return LOOP_ROOM_FIT - (RAP_BLEND_COST if rap else 0.0)
    if recipe.name == "tempo_bridge":
        return TEMPO_BRIDGE_FIT - (RAP_BLEND_COST if rap else 0.0)
    if recipe.name == "bass_swap_blend":
        fit = 0.95 if gap <= 0.03 else 0.72
        if rap:
            fit -= 0.3
        if a.family == "dance" or b.family == "dance":
            fit += 0.05
        return fit
    if recipe.name == "filter_sweep":
        return 0.86 if gap <= 0.03 else 0.68
    if recipe.name == "tempo_ramp":
        return 0.6
    if recipe.name == "cut_on_one":
        return 0.48 if rap else 0.36
    if recipe.name == "echo_out":
        return 0.70
    if recipe.name == "delay_throw":
        return 0.72
    if recipe.name == "reverb_wash":
        return 0.68 if b.energy <= a.energy else 0.62
    if recipe.name == "drop_swap":
        # Shines on energetic dance/afro/hiphop drops and energy lifts
        return 0.78 if (b.energy >= a.energy or rap or b.family in {"dance", "afro"}) else 0.58
    if recipe.name == "hp_tension_cut":
        # Open-format & club tension builder on tempo gaps or rising energy
        return 0.76 if (gap > 0.03 or b.energy > a.energy) else 0.62
    if recipe.name == "vinyl_brake":
        # Classic open-format reset for tempo or genre jumps
        return 0.74 if (gap > 0.06 or a.family != b.family) else 0.50
    if recipe.name == "loop_roll_build":
        # Peak club tension builder for dance/afro/pop energy lifts
        return 0.78 if (b.energy > a.energy and b.family in {"dance", "afro", "pop"}) else 0.56
    if recipe.name == "double_drop":
        # High-impact bass/DnB/dance synchronized drop when both songs carry drops
        return 0.90 if (b.family in {"dance", "afro"} and gap <= 0.045) else 0.72
    return 0.5


def _context_move_bonus(
    recipe: Recipe,
    a: SongInfo,
    b: SongInfo,
    exit_cue: Cue,
    entry_cue: Cue,
    bars: int,
    gap: float,
    blend_gap: float,
    pb: Playbook | None,
) -> float:
    """Score how specifically well THIS move fits THIS track pair's musical anatomy. A recipe
    that knows its own moment says so (`Recipe.bonus`)."""
    if recipe.bonus is not None:
        return recipe.bonus(a, b, exit_cue, entry_cue, bars, gap, blend_gap, pb)
    name = recipe.name
    energy_delta = b.energy - a.energy
    if name == "double_drop":
        if pb and pb.allow_double_drop and entry_cue.kind == "drop":
            return 0.10
        return -0.06
    if name == "drop_swap" and (entry_cue.kind in {"drop", "chorus"} and energy_delta >= 0.08):
        return 0.09
    if name == "hp_tension_cut" and (energy_delta >= 0.06 or blend_gap > 0.045):
        return 0.07
    if name == "loop_roll_build" and entry_cue.kind in {"drop", "chorus"} and energy_delta >= 0.10:
        return 0.08
    if name == "vinyl_brake" and b.bpm < a.bpm * 0.90:
        return 0.07
    if name == "reverb_wash" and energy_delta <= -0.06:
        return 0.07
    if name == "filter_sweep":
        a_cent = a.centroid_mean(max(exit_cue.bar - 4, 0), exit_cue.bar)
        b_cent = b.centroid_mean(entry_cue.bar, entry_cue.bar + 4)
        if abs(a_cent - b_cent) > 600.0:
            # Contrasting brightness shines with opposing HPF/LPF filter sculpting
            return 0.05
    if name == "bass_swap_blend" and blend_gap <= 0.03 and bars >= 8:
        return 0.05
    if name == "cut_on_one":
        return 0.02 if (pb and pb.avoid_overlap) else -0.08
    return 0.0
