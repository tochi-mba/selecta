"""The mix context of one hosted seam, however it is asked for (audit C10).

A seam made on the workers carries a mix context (`hosted_render._core_part`, hashed into its
input by `workers.engine_core.hash_part`): what the member said about the pair, and what the mix
around it asks of the planner. The player in the cloud library asks for one seam at a time
(`hosted_pairs.pair_state`, `POST /api/hosted/seams`); a hosted mix and its export ask for every
seam of the mix at once (`hosted_render.mix_state`). Before, each built its own context: the
pair route added the shared bars of a pair whose chords the member said line up
(`hosted_brain.studio_context`, `cloud.key_moved_blend`) and the mix did not, so the same pair
in the same place made a different seam for the export than the one the player played. Both now
build it here:

- `pair_context`: what belongs to the pair (the shared bars, then the member's verdicts and
  answers, `hosted_brain.pair_preferences`, which win where both speak);
- `seam_context`: that, plus the mix around it: earlier moves for an automatic hand-off
  (`used_moves`, and the last `RECENT_MOVES` of `recent_moves`) and, when the mix needs it, the
  second the seam out of A may not start before (`leave_after`, the previous seam's
  `b_source_end`). None when nothing is said, so a seam with no context keeps its hash.

The player never sends `leave_after` today; the mix adds it only when its baseline seam would
start inside the previous one (docs/todo).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from selecta import hosted_brain

# the earlier moves an automatic hand-off hears about, newest last (web/src/cloud/cloudSeams.ts)
RECENT_MOVES = 4


def pair_context(engine, workspace_id: str, a_sha256: str, b_sha256: str, *,
                 prefs: Mapping[str, Any] | None = None, read_prefs: bool = True
                 ) -> dict[str, Any]:
    """What the member said about the pair A to B: the bars they share when their chords line
    up, then their verdicts and answers (`prefs`, read here unless given or `read_prefs` is
    off). Empty when nothing is said."""
    context: dict[str, Any] = dict(
        hosted_brain.studio_context(engine, workspace_id, a_sha256, b_sha256) or {}
    )
    if prefs is None and read_prefs:
        pair = (a_sha256.lower(), b_sha256.lower())
        prefs = hosted_brain.pair_preferences(engine, workspace_id, [pair]).get(pair)
    context.update(prefs or {})
    return context


def seam_context(pair: Mapping[str, Any] | None, *, move: str | None,
                 used_moves: Mapping[str, int] | None = None,
                 recent_moves: Sequence[str] | None = None,
                 leave_after: float | None = None) -> dict[str, Any] | None:
    """The seam's whole mix context (module notes): the pair's, the earlier moves when the
    hand-off's move is the planner's to choose, and `leave_after` when given. None when empty."""
    context = dict(pair or {})
    if move is None and used_moves:
        context["used_moves"] = dict(used_moves)
    if move is None and recent_moves:
        context["recent_moves"] = list(recent_moves)[-RECENT_MOVES:]
    if leave_after is not None:
        context["leave_after"] = round(float(leave_after), 4)
    return context or None


__all__ = ["RECENT_MOVES", "pair_context", "seam_context"]
