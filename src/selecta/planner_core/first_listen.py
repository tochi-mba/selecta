"""A member's first mix: open on a strong hand-off, and say how strong each hand-off is.

People remember an experience by its best moment and its ending (docs/research/worth-paying-for.md,
3.6), so the first blend a new member hears should be a strong one. Nothing here invents a score:
both functions read `beam.handoff_quality`, the number the planner already ranks pairs by, which
comes from what listeners rated.

`strong_opening` only chooses among the songs the planner would open with anyway (the same
shortlist `vibes._opening_song` draws from), so the mix keeps its energy shape. Flag
`mixes.first_peak` decides whether a route asks for it.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from selecta.analysis.song import SongInfo
from selecta.planner_core.arc import target_energy
from selecta.planner_core.beam import _Riders, handoff_quality
from selecta.planner_core.names import clean_artist

OPENERS = 5
"""How many songs nearest the start of the energy shape may open the mix: the planner's own
shortlist size (`vibes._opening_song`)."""


def lead_artist(song: SongInfo) -> str:
    return clean_artist(song.artist).casefold()


def strong_opening(
    found: list[SongInfo],
    traits: Mapping[int, Any],
    arc: str,
    energy_arc: Sequence[float] | None = None,
) -> int | None:
    """The song to open a first mix on: of the few nearest the start of the energy shape, the one
    with the strongest hand-off into some other artist's song. None when there is nothing to
    choose between. `traits` is the idea's own reading of each song (`vibes.Traits`), whose energy
    is what the planner's opening shortlist is drawn by."""
    if len(found) < 2:
        return None
    start = target_energy(0.0, arc, energy_arc)
    usable = [song for song in found if song.exit_cues()] or list(found)
    usable.sort(key=lambda song: abs(traits[song.id].energy - start))
    riders = _Riders()

    def best_out(song: SongInfo) -> float:
        return max(
            (
                handoff_quality(song, other, riders)
                for other in found
                if other.id != song.id and lead_artist(other) != lead_artist(song)
            ),
            default=-1.0,
        )

    # the first of equals wins, which is the one nearest the start of the shape
    best = max(usable[:OPENERS], key=best_out, default=None)
    return None if best is None else best.id


def seam_strengths(order: Sequence[SongInfo]) -> list[dict[str, Any]]:
    """How the planner rates each hand-off in a finished order: the song it leaves, the song it
    enters, and `handoff_quality` for the pair, rounded for the wire."""
    riders = _Riders()
    return [
        {"from": a.id, "to": b.id, "score": round(float(handoff_quality(a, b, riders)), 3)}
        for a, b in zip(order, order[1:], strict=False)
    ]
