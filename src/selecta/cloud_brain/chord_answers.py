"""The member's answers on Harmonic matches, for the account's planner
(`cloud.harmonic_answers_shape_mixes`; what they do is `planner_core.chord_answers`).

A Yes or No on a chord match is kept on the link in the account's own `seam_book`
(`POST /api/discoveries/{id}/review`). Everything that plans for the account reads them through
here, in the caller's workspace only (`EngineStore`), so one account's answers never reach
another's mixes:

- `taught` puts them into the `SeamMemory` the planning routes and the uploaded-music order pass
  the planner (`planning_routes._memory`, `hosted_brain.plan_order`);
- `pair_chords` says, for each hand-over of an uploaded-music mix, the bars its two songs share
  when the member said yes to them, which rides in the seam job's mix context to the worker's
  transition chooser (`hosted_brain.pair_preferences`, `workers.engine_core.core_seam`).

Off, nothing is read and the planner plans exactly as before.
"""

from __future__ import annotations

from collections.abc import Iterable

from selecta import flags
from selecta.engine_store import EngineStore
from selecta.planner_core.memory import SeamMemory

FLAG = "cloud.harmonic_answers_shape_mixes"


def on() -> bool:
    """The flag for this request's account (the Cloud app binds its answers)."""
    try:
        return flags.on(FLAG)
    except KeyError:
        return False


def taught(memory: SeamMemory, store: EngineStore) -> SeamMemory:
    """`memory` with this workspace's answers on Harmonic matches, when the flag is on."""
    if not on() or not store.workspace_id:
        return memory
    from selecta.engine_store import discovery

    memory.learn_chord_answers(discovery.answered(store))
    return memory


def pair_chords(
    store: EngineStore, pairs: Iterable[tuple[int, int]]
) -> dict[tuple[int, int], list[int]]:
    """For each (A, B) hand-over whose songs the member said line up, the bars they share, A
    playing first, as `Lined.as_list` gives them. Empty when the flag is off."""
    wanted = list(pairs)
    if not wanted:
        return {}
    memory = taught(SeamMemory(), store)
    if not memory.chords_yes:
        return {}
    found: dict[tuple[int, int], list[int]] = {}
    for a, b in wanted:
        lined = memory.chords_line_up(a, b)
        if lined is not None:
            found[(a, b)] = lined.as_list()
    return found


__all__ = ["FLAG", "on", "pair_chords", "taught"]
