"""Which saved seams are stale: made before cuts became the last resort, or an auto
`cut_on_one` fallback saved before the current transition engine (`ENGINE_REV`)."""

from __future__ import annotations

from selecta import flags

ENGINE_REV = 2
"""Bumped when transition routing/shaping improves so stale auto `cut_on_one` fallbacks refresh
once without re-rendering existing good blends."""


def swapped_by_old_fallback(state: dict) -> bool:
    """Seams from before cuts became the last resort, or stale auto `cut_on_one` fallbacks/warnings
    saved before the upgraded transition engine (`ENGINE_REV`)."""
    if state.get("status") != "ready":
        return False
    req_move = (state.get("request") or {}).get("move")
    if "tried" not in state:
        return state.get("style") != req_move
    if (
        flags.on("planner.smart_routing")
        and req_move in (None, "auto")
        and state.get("style") == "cut_on_one"
        and (state.get("fell_back") or state.get("passed") is False)
        and int(state.get("engine_rev") or 0) < ENGINE_REV
    ):
        return True
    return False
