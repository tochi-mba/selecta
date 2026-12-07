"""The technique ledger: how often a mix may reach for a trick the crowd notices.

A trick that repeats loses its magic, and a set full of them sounds algorithmic, which the owner's
listening notes rate lowest. The research behind the numbers is in docs/research/dj-craft-2.md
("Whole-mix quality" and "Creative exits"):

- flashy techniques are at most 15% of transitions: one needs the `FLASHY_EVERY - 1` transitions
  before it free of any other (one in seven is 14%), so the share holds over any stretch of a mix,
  its first minutes included;
- the same signature technique never twice within `REPEAT_SPACING` transitions;
- a mashup at most once every 20 minutes, a backspin at most once an hour (`MIN_SECONDS_APART`).

`recent` is the mix's transitions so far, oldest first. Each is a move name, or a `Played` when
more is known: the techniques it used beyond its move (a finishing pass can add one, as the drop
lift adds `KILL_SLAM`) and the second of the mix it played at. Any length is read; the planning
routes keep `RECENT_WINDOW`. Where the time of a transition is not known, a transition counts as
`TYPICAL_TRANSITION_SECONDS`.

Pure: the planner core asks `penalty` for each candidate move (`move_fit._variety_delta`), and a
finishing pass asks `allowed` before adding a technique of its own.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

KILL_SLAM = "kill_slam"
"""Not a move: what a script's `meta["techniques"]` says when the drop lift (`planner.drop_lift`)
killed the low end before B's drop and slammed it back on the one."""
META_KEY = "techniques"
"""The script meta key a finishing pass lists the techniques it added under."""

WORD_MOVES = frozenset({"word_cut", "word_blend", "phrase_roll", "word_exchange"})
FLASHY = frozenset(
    {
        "backspin",
        "vinyl_brake",
        "loop_roll_build",
        *WORD_MOVES,
        "mashup",
        "acapella_out",
        KILL_SLAM,
    }
)
"""Techniques a listener hears as a trick rather than a mix."""
SIGNATURE = FLASHY | {"reverse_reverb"}
"""Techniques the repeat rule watches: every flashy one, and the effects too distinct to repeat
close together. Blends, cuts and plain exits repeat as a DJ's ordinary vocabulary does."""

FLASHY_SHARE = 0.15
FLASHY_EVERY = math.ceil(1 / FLASHY_SHARE)
"""One flashy technique in this many transitions at most (7: 14%)."""
REPEAT_SPACING = 3
RECENT_WINDOW = 12
"""How many past transitions the planning routes keep for this ledger."""
MIN_SECONDS_APART = {"mashup": 20 * 60.0, "backspin": 60 * 60.0}
TYPICAL_TRANSITION_SECONDS = 210.0
"""A song's usual time in a mix, for counting minutes when the clock isn't known."""
PENALTY = 0.5
"""What a candidate loses in the planner's score for each rule it would break: enough that a
move breaking one never beats one that doesn't, short of a pair with nothing else."""


@dataclass(frozen=True)
class Played:
    """One transition in the mix: the techniques it used, and the second of the mix it played
    at when that is known."""

    techniques: tuple[str, ...]
    at: float | None = None


Recent = Sequence["str | Played"]


def techniques_of(move: str, meta: Mapping | None = None) -> tuple[str, ...]:
    """Every technique a transition used: its move, then what its script's meta lists under
    `META_KEY`, each once."""
    found = [move]
    extra = meta.get(META_KEY) if isinstance(meta, Mapping) else None
    if isinstance(extra, (list, tuple)):
        found += [str(name) for name in extra]
    return tuple(dict.fromkeys(found))


def played(move: str, meta: Mapping | None = None, at: float | None = None) -> Played:
    """A transition as the ledger keeps it, from its move and its script's meta."""
    return Played(techniques_of(move, meta), at)


def _entries(recent: Recent) -> list[Played]:
    return [entry if isinstance(entry, Played) else Played((str(entry),)) for entry in recent]


def flashy_share(recent: Recent) -> float:
    """The share of these transitions that used a flashy technique, 0 for none."""
    entries = _entries(recent)
    if not entries:
        return 0.0
    return sum(1 for entry in entries if FLASHY.intersection(entry.techniques)) / len(entries)


def breaks(technique: str, recent: Recent, *, now: float | None = None) -> tuple[str, ...]:
    """The rules `technique` would break as the next transition, in plain words; empty when it
    is fine. `now`: the second of the mix this transition would play at, when known."""
    entries = _entries(recent)
    found: list[str] = []
    if technique in FLASHY:
        window = entries[-(FLASHY_EVERY - 1) :]
        if any(FLASHY.intersection(entry.techniques) for entry in window):
            found.append(f"a flashy move played in the last {FLASHY_EVERY - 1} transitions")
    recent = entries[-REPEAT_SPACING:]
    if technique in SIGNATURE and any(technique in entry.techniques for entry in recent):
        found.append(f"the same move played in the last {REPEAT_SPACING} transitions")
    apart = MIN_SECONDS_APART.get(technique)
    if apart is not None:
        for back, entry in enumerate(reversed(entries), start=1):
            if technique not in entry.techniques:
                continue
            if now is not None and entry.at is not None:
                since = now - entry.at
            else:
                since = back * TYPICAL_TRANSITION_SECONDS
            if since < apart:
                found.append(f"it played about {round(since / 60)} minutes ago")
            break
    return tuple(found)


def allowed(techniques: str | Iterable[str], recent: Recent, *, now: float | None = None) -> bool:
    """Whether a transition using these techniques breaks none of the rules."""
    names = (techniques,) if isinstance(techniques, str) else tuple(techniques)
    return not any(breaks(name, recent, now=now) for name in names)


def penalty(techniques: str | Iterable[str], recent: Recent, *, now: float | None = None) -> float:
    """What the planner takes off a candidate's score for the rules it would break."""
    names = (techniques,) if isinstance(techniques, str) else tuple(techniques)
    return PENALTY * sum(len(breaks(name, recent, now=now)) for name in names)


def _seconds(value: object) -> float | None:
    ok = isinstance(value, (int, float)) and not isinstance(value, bool)
    return float(value) if ok and math.isfinite(value) else None


def from_context(context: Mapping | None) -> tuple[list[Played], float | None]:
    """The mix so far as a hosted seam's mix context carries it, read as the worker reads it
    (`workers.engine_handlers._played_before`, `engine_core.core_seam`): each earlier transition
    of `played` (its move, the techniques it used, the second it played at), else the move names
    of `recent_moves`, the last `RECENT_WINDOW` of them; and `at`, the second of the mix the seam
    plays at. Anything malformed is read as nothing."""
    if not isinstance(context, Mapping):
        return [], None
    found: list[Played] = []
    raw = context.get("played")
    if isinstance(raw, (list, tuple)):
        for one in raw:
            if not isinstance(one, Mapping) or not isinstance(one.get("move"), str):
                continue
            if not one["move"]:
                continue
            extra = [name for name in one.get("techniques") or () if isinstance(name, str)]
            found.append(played(one["move"], {META_KEY: extra}, _seconds(one.get("at"))))
    if not found:
        names = context.get("recent_moves")
        if isinstance(names, (list, tuple)):
            found = [Played((name,)) for name in names if isinstance(name, str) and name]
    return found[-RECENT_WINDOW:], _seconds(context.get("at"))


__all__ = [
    "FLASHY",
    "FLASHY_EVERY",
    "FLASHY_SHARE",
    "KILL_SLAM",
    "META_KEY",
    "MIN_SECONDS_APART",
    "PENALTY",
    "RECENT_WINDOW",
    "REPEAT_SPACING",
    "SIGNATURE",
    "TYPICAL_TRANSITION_SECONDS",
    "Played",
    "allowed",
    "breaks",
    "flashy_share",
    "from_context",
    "penalty",
    "played",
    "techniques_of",
]
