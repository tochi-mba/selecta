"""Variations of vocals out (`move.acapella_out`): how long A's voice plays alone, how its band
leaves, and how the voice meets B (docs/research/move-variations.md, "Vocals out").

The length that starts on A's last sung line is the one a DJ would pick, so the voice alone is
one whole line, not a line cut in half; with no synced lyrics the length stays today's (two bars
when they fit in four seconds, else one).
"""

from __future__ import annotations

from selecta.planner_core.variations import Choice, Variation, compose
from selecta.planner_core.variations.exits import (
    CALMER,
    CLEAR,
    FALLING,
    QUIET_VOICE,
    RISING_LIFT,
    ROOMY,
    SOME,
    STRONG,
)
from selecta.planner_core.variations.moment import Moment

MOST_SECONDS = 4.0
"""The voice alone for at most this long (`recipes.acapella.MOST_SECONDS`)."""
LINE_MATCH_BARS = 0.35
"""A length within this many bars of A's last line's start counts as starting on it."""


def _lengths(m: Moment) -> list[Choice]:
    standard = m.a_voice_bars
    found = [Choice("shaped", {"alone_bars": None}, standard=True)]
    if standard is None:
        return found
    line = m.a_line_start / m.bar_a if m.a_line_start is not None and m.bar_a > 0 else None

    def on_line(count: float) -> float:
        if line is None:
            return 0.0
        miss = abs(count - line)
        if miss <= LINE_MATCH_BARS:
            return STRONG
        return -SOME if miss >= 1.0 else 0.0

    standard_on_line = on_line(float(standard))
    found = [Choice("shaped", {"alone_bars": None}, standard=True, evidence=standard_on_line)]
    for count, key, words in (
        (0.5, "half-bar", "half a bar of voice alone"),
        (1.0, "one-bar", "one bar of voice alone"),
    ):
        if count >= standard or m.a_sings_end < QUIET_VOICE:
            continue
        found.append(
            Choice(
                key,
                {"alone_bars": count},
                words,
                on_line(count) + (SOME if count == 0.5 and m.bpm_a < 90.0 else 0.0),
            )
        )
    return found


def acapella_out(m: Moment) -> Variation | None:
    """Vocals out's variation, or None where A can't drop to its voice at this exit (the move
    is refused there anyway)."""
    if m.a_voice_bars is None:
        return None
    hit = m.b_hits and m.lift > RISING_LIFT
    calm = m.a_trend < FALLING or m.lift < CALMER
    band = [
        Choice("falls", {"band_exit": "fall"}, standard=True),
        Choice(
            "filtered",
            {"band_exit": "filter"},
            "the band filtered away",
            (CLEAR if calm else 0.0) + (SOME if m.outro else 0.0) - (CLEAR if hit else 0.0),
        ),
        Choice(
            "stops",
            {"band_exit": "stop"},
            "the band stopping dead",
            (STRONG if hit else 0.0)
            + (SOME if m.a_energy >= 0.65 else 0.0)
            - (CLEAR if calm else 0.0),
        ),
    ]
    into_b = [
        Choice("eases", {"voice_out": "ease"}, standard=True),
        Choice(
            "echo",
            {"voice_out": "echo"},
            "the last word ringing into an echo",
            (STRONG if m.b_runway >= ROOMY else 0.0)
            - (STRONG if m.b_runway < 0.65 else 0.0)
            - (SOME if hit else 0.0),
        ),
    ]
    return compose("acapella_out", [_lengths(m), band, into_b], "vocals out")


__all__ = ["acapella_out"]
