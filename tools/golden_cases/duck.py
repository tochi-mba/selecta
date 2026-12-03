"""Device-render golden cases: Kick ducking (`render.low_duck`), lane L3; case `low-duck`.

A's low band dips under each of B's kicks through the overlap; both engines snap
each hit to the same low-band rise, so the case matches sample for sample (family a).
The lane's cases go here (module notes in golden_cases/__init__.py); the foundation has none.
"""

from __future__ import annotations


def songs(kit) -> list[dict]:
    """Synthetic songs this lane adds after the core five."""
    return []


def cases(kit, by_name: dict[str, dict]) -> list[dict]:
    """This lane's cases."""
    return []
