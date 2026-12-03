"""Device-render golden cases: Drop lift (`planner.drop_lift`), lane L4; case `kill-slam-lift`.

The low end killed before B's drop and slammed back on the one: curves only, so
the case checks the limiter at parity.
The lane's cases go here (module notes in golden_cases/__init__.py); the foundation has none.
"""

from __future__ import annotations


def songs(kit) -> list[dict]:
    """Synthetic songs this lane adds after the core five."""
    return []


def cases(kit, by_name: dict[str, dict]) -> list[dict]:
    """This lane's cases."""
    return []
