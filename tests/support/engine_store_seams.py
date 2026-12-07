"""Helpers that test_engine_store_seams.py shares with other test files.

They moved here so no test file imports another (T-20261207-43cf).
"""

from __future__ import annotations

from selecta.planner_core.memory import RULES_VERSION


def _ready(
    key: str,
    a: int,
    b: int,
    *,
    rating: str | None = None,
    rated_at: float = 0.0,
    style: str = "bass_swap_blend",
    passed: bool = True,
) -> dict:
    state = {
        "status": "ready",
        "key": key,
        "request": {"a": a, "b": b, "move": "auto"},
        "style": style,
        "label": "Blend",
        "why": "fits",
        "fell_back": False,
        "tried": [],
        "rules": RULES_VERSION,
        "exit_bar": 64,
        "entry_bar": 8,
        "placed_bars": 8,
        "a_source_start": 100.0,
        "b_source_end": 12.0,
        "duration": 1.0,
        "switch_at": 0.5,
        "preview_seam": 12.0,
        "bars": 8,
        "passed": passed,
        "near_miss": False,
        "checks": [],
        "pair": {"gap": 0.01, "keys": 1, "grid": 0.9},
    }
    if rating is not None:
        state.update(rating=rating, rated_at=rated_at, note="")
    return state
