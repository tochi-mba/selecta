"""Device-render golden cases: Song edits (`planner.song_edits`), lane L2.

A song played as several spans of itself, joined on downbeats with short
equal-power ramps (`engine/playMap.ts` on the device).

No cases: a golden case is one rendered transition (a `TransitionScript` and its clip), and an
edit is not one. It changes how a song plays between its transitions, never a transition's clip,
so every fixture here is the same with `planner.song_edits` on or off. The edit's own parity
between the engines is held in the tests instead: `tests/test_song_edits.py` (Python,
`render.edited_native.edited`) and `web/src/engine/playMap.test.ts` (`editedChannels`) join the
same integer-built signal through the same spans and check the same samples against the same
numbers.
"""

from __future__ import annotations


def songs(kit) -> list[dict]:
    """Synthetic songs this lane adds after the core five."""
    return []


def cases(kit, by_name: dict[str, dict]) -> list[dict]:
    """This lane's cases."""
    return []
