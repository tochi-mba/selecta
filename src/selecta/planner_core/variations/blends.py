"""Variations of the beatmatched blends and the finishing passes that work on them: filter sweep,
bass swap, the kick duck and tone match (docs/research/move-variations.md, "Filter sweep",
"Bass swap", "Kick duck and tone match").

A pair with one drummer at a time (`rhythm.one_drummer`) keeps the standard bass swap: its highs
already trade with its kick on the phrase line, and a gap or a slow trade would let two drummers
play at once or leave none.
"""

from __future__ import annotations

from selecta.planner_core.variations import Choice, Variation, compose
from selecta.planner_core.variations.exits import (
    CALMER,
    CLEAR,
    FALLING,
    HEAVY_SUB,
    RISING_LIFT,
    SOME,
    STRONG,
)
from selecta.planner_core.variations.moment import Moment

LATE_VOICE = 0.45
"""A sings at least this much over the overlap: hold its filter open for the first half, so its
voice rides B's beat longer (owner, reel dj-craft-2, clip 16)."""
DARK_INTRO_HZ = 1300.0
"""B's first bars darker than this: a lowpass opening on them is barely heard."""
LIGHT_SUB = 0.35
STEADY_GAP = 0.03
"""A tempo gap under this keeps a slow bass trade in time."""
HIGHS_FIRST_HZ = 2200.0


def filter_sweep(m: Moment) -> Variation:
    """Which way A leaves (thinning to its highs, or darkening to its lows), when its filter
    starts, and whether B is filtered too."""
    direction = [
        Choice("thin-away", {"direction": "thin"}, standard=True),
        Choice(
            "darken-away",
            {"direction": "darken"},
            "the first song darkening away",
            (CLEAR if m.lift < CALMER else 0.0)
            + (SOME if m.a_trend < FALLING else 0.0)
            - (CLEAR if m.lift > RISING_LIFT else 0.0),
        ),
    ]
    timing = [
        Choice("whole", {"late": False}, standard=True),
        Choice(
            "late",
            {"late": True},
            "the first song's voice riding longer before the filter",
            STRONG if m.a_sings_overlap >= LATE_VOICE else 0.0,
        ),
    ]
    sides = [
        Choice("both", {"filter_b": True}, standard=True),
        Choice(
            "a-only",
            {"filter_b": False},
            "the next song coming in unfiltered",
            (CLEAR if m.b_bright < DARK_INTRO_HZ else 0.0) + (SOME if m.b_energy < 0.35 else 0.0),
        ),
    ]
    return compose("filter_sweep", [direction, timing, sides], "filter sweep")


def bass_swap_blend(m: Moment) -> Variation:
    """How the low end changes hands (on the line, with a gap before B's bass lands, or traded
    slowly over two or four bars) and how B comes in (a full fade, or its highs first)."""
    if m.one_drummer:
        return compose(
            "bass_swap_blend", [[Choice("line", {"trade": "line"}, standard=True)]], "bass swap"
        )
    heavy = m.a_sub >= HEAVY_SUB and m.b_sub >= HEAVY_SUB
    light = m.a_sub < LIGHT_SUB and m.b_sub < LIGHT_SUB
    long_line = m.playbook == "trance_prog" or (light and m.gap < STEADY_GAP)
    trade = [Choice("line", {"trade": "line"}, standard=True)]
    if m.bars >= 8:
        trade.append(
            Choice(
                "bass-gap",
                {"trade": "gap"},
                "a two-beat gap before the next song's bass lands",
                (STRONG if m.b_hits and m.lift >= 0.03 and heavy else 0.0)
                - (CLEAR if m.lift < 0.0 else 0.0),
            )
        )
        trade.append(
            Choice(
                "slow-two",
                {"trade": "slow", "trade_beats": 8.0},
                "the bass traded slowly over two bars",
                (CLEAR if long_line else 0.0)
                - (CLEAR if heavy else 0.0)
                - (STRONG if m.gap >= 0.06 else 0.0),
            )
        )
    if m.bars >= 16:
        trade.append(
            Choice(
                "slow-four",
                {"trade": "slow", "trade_beats": 16.0},
                "the bass traded slowly over four bars",
                (STRONG if m.playbook == "trance_prog" and light else 0.0)
                + (SOME if long_line else 0.0)
                - (STRONG if heavy or m.gap >= 0.06 else 0.0),
            )
        )
    entry = [Choice("full-fade", {"entry": "fade"}, standard=True)]
    if m.bars >= 16:
        entry.append(
            Choice(
                "highs-first",
                {"entry": "highs_first"},
                "the next song's highs arriving first",
                (CLEAR if m.b_bright >= HIGHS_FIRST_HZ else 0.0)
                + (SOME if m.b_energy >= 0.6 else 0.0)
                - (SOME if m.a_sings_overlap >= 0.5 else 0.0),
            )
        )
    return compose("bass_swap_blend", [trade, entry], "bass swap")


def low_duck(a_sub: float, b_sub: float, bpm_b: float) -> Variation:
    """How deep A's low end dips under B's kicks, and how fast it comes back: deeper when both
    low ends are heavy, shallower when both are light; a 32nd's release at 140 BPM and up, where
    a 16th already reads as pumping."""
    heavy = a_sub >= HEAVY_SUB and b_sub >= HEAVY_SUB
    light = a_sub < LIGHT_SUB and b_sub < LIGHT_SUB
    depth = [
        Choice("std-depth", {"depth_db": 3.5}, standard=True),
        Choice("shallow", {"depth_db": 2.5}, "a shallow duck", CLEAR if light else 0.0),
        Choice(
            "deep",
            {"depth_db": 5.0},
            "a deep duck",
            (CLEAR if heavy else 0.0) + (SOME if max(a_sub, b_sub) >= 0.75 else 0.0),
        ),
    ]
    release = [
        Choice("sixteenth", {"release_steps": 16}, standard=True),
        Choice(
            "thirty-second",
            {"release_steps": 32},
            "a quick release",
            STRONG if bpm_b >= 140.0 else 0.0,
        ),
    ]
    return compose("low_duck", [depth, release], "duck")


def tone_match(gap_db: float, family_change: bool) -> Variation:
    """How much of the tone gap between the two songs B is moved across: less for a small gap,
    more for a big one or a change of genre family."""
    share = [
        Choice("half", {"share": 0.5}, standard=True),
        Choice("light", {"share": 0.35}, "a lighter tone match", CLEAR if gap_db < 2.0 else 0.0),
        Choice(
            "firm",
            {"share": 0.65},
            "a firmer tone match",
            (CLEAR if gap_db >= 5.0 else 0.0) + (SOME if family_change else 0.0),
        ),
    ]
    return compose("tone_match", [share], "tone match")


__all__ = ["bass_swap_blend", "filter_sweep", "low_duck", "tone_match"]
