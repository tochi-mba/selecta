"""Device-render golden cases: Mashup and vocals out (`move.mashup`, `move.acapella_out`), lane L1.

A's vocal stem over B's own beat for a section, and A's voice alone into B's
slam. Stem windows are named in the script, so the resolver serves them by name.
The lane's cases go here (module notes in golden_cases/__init__.py); the foundation has none.
"""

from __future__ import annotations


def songs(kit) -> list[dict]:
    """Synthetic songs this lane adds after the core five."""
    return []


def cases(kit, by_name: dict[str, dict]) -> list[dict]:
    """This lane's cases."""
    return []
