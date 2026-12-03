"""Device-render golden cases: Song edits (`planner.song_edits`), lane L2.

A song played as several spans of itself, joined on downbeats with short
equal-power ramps (`engine/playMap.ts` on the device).
The lane's cases go here (module notes in golden_cases/__init__.py); the foundation has none.
"""

from __future__ import annotations


def songs(kit) -> list[dict]:
    """Synthetic songs this lane adds after the core five."""
    return []


def cases(kit, by_name: dict[str, dict]) -> list[dict]:
    """This lane's cases."""
    return []
