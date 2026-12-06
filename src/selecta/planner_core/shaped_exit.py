"""Where a shaped exit begins, for the audit's entry level (`audit.entry_before_shaping`).

A filter drop sweeps A's low end away over its last bars, a drop swap high-passes A for its
breath, and a loop roll repeats A's last bar ever shorter under a rising filter, all so that B
slams in full. The entry level check compares B just after the overlap with A just before it,
and for these three cuts "just before" is A already thinned: on two songs at one loudness it read
the filter drop 9.2 dB, the loop roll 4.0 and the drop swap 3.5 over its 2.5 dB limit, so every
one failed and was repaired away (T-20261204-ce7f). This pass writes where A's shaping begins as
`meta["entry_from"]`, and both audits (`audit.checks._entry_level`, the browser's `audit.ts`) read
A before it, as they read A before a drop lift's kill. It changes no sound: only where the check
listens. The script carries the reading, so the device's audit, which reads no flags, follows it.
"""

from __future__ import annotations

from dataclasses import replace

from selecta.analysis.song import SongInfo
from selecta.render.script import TransitionScript

ENTRY_FROM = "entry_from"
SHAPING_STARTS = {
    "hp_tension_cut": "sweep_start",
    "drop_swap": "breath_start",
    "loop_roll_build": "roll_start",
}
"""Each shaped cut's style and the meta key its recipe (`recipes/exits.py`) records the start of
A's shaping under."""


def shaped_from(script: TransitionScript) -> float | None:
    """Where A's exit shaping begins, in clip seconds, or None for a move that shapes no exit
    before its overlap."""
    key = SHAPING_STARTS.get(script.style)
    at = script.meta.get(key) if key else None
    if isinstance(at, (int, float)) and not isinstance(at, bool) and at < script.overlap[0]:
        return float(at)
    return None


def apply(script: TransitionScript, a: SongInfo, b: SongInfo) -> TransitionScript:
    """`script` with `meta["entry_from"]` set where its exit shaping begins; unchanged otherwise."""
    at = shaped_from(script)
    if at is None:
        return script
    return replace(script, meta={**script.meta, ENTRY_FROM: at})
