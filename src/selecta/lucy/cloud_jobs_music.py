"""The music sense behind Lucy's page jobs (`cloud_jobs`): tempo gaps, key steps, verdicts on a
transition, bridge songs, chapters of a mix and the next songs for a steer.

Everything here reads measured facts only (`cloud_port.CloudData.measured`: tempo, Camelot key
and energy, the member's own corrections first). An unknown fact stays unknown: a transition
with nothing measured is "unknown", never guessed smooth. And a pair the member rated "no" in
the harmonic Match Deck (`TasteSnapshot.harmonic_no`) is never suggested, in either order.

Pure functions over plain values, so each rule is tested without a database.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from selecta.analysis.key import camelot_distance

ROUGH_TEMPO = 0.06
"""A tempo gap above 6% (after half and double time) is rough to beatmatch."""
ROUGH_KEY = 2
"""More than two steps round the Camelot wheel clashes on a long blend."""
BRIDGES = 10
"""Bridge songs offered at most for one transition."""
_CODE = re.compile(r"^(1[0-2]|[1-9])[AB]$")

Fact = Mapping[str, Any]


def pair(a: int, b: int) -> tuple[int, int]:
    """A pair of songs in one order, as the taste graph keeps rated pairs."""
    return (a, b) if a <= b else (b, a)


def tempo_gap(a: float | None, b: float | None) -> float | None:
    """How far apart two tempos are, as a fraction, counting half and double time as the same
    beat. None when either is unknown."""
    if not a or not b or a <= 0 or b <= 0:
        return None
    return min(abs(a / b - 1.0), abs(2 * a / b - 1.0), abs(a / (2 * b) - 1.0))


def key_steps(a: str | None, b: str | None) -> int | None:
    """Steps round the Camelot wheel (one more for a major and minor switch), or None."""
    if not a or not b or not _CODE.match(a) or not _CODE.match(b):
        return None
    return camelot_distance(a, b)


@dataclass(frozen=True)
class Verdict:
    """One transition, as the audit says it."""

    verdict: str
    """"smooth", "rough", "you said no", "you said yes" or "unknown"."""
    tempo_gap_pct: int | None
    key_steps: int | None
    predicted_move: str | None = None
    compat_score: int | None = None
    harmonic_relation: str | None = None


def judge(a: int, b: int, facts: Mapping[int, Fact], rated_no: set[tuple[int, int]],
          rated_yes: set[tuple[int, int]]) -> Verdict:
    """The member's own rating first, then measured tempo, key, and predicted engine move."""
    from selecta.lucy.transition_context import predict_transition

    one, two = facts.get(a) or {}, facts.get(b) or {}
    gap = tempo_gap(one.get("bpm"), two.get("bpm"))
    steps = key_steps(one.get("key"), two.get("key"))
    pct = None if gap is None else round(gap * 100)
    pred = predict_transition(a, b, facts, rated_no=rated_no, rated_yes=rated_yes)
    if pair(a, b) in rated_no:
        return Verdict(
            "you said no", pct, steps, pred.predicted_move, pred.compat_score,
            pred.harmonic_relation,
        )
    if pair(a, b) in rated_yes:
        return Verdict(
            "you said yes", pct, steps, pred.predicted_move, pred.compat_score,
            pred.harmonic_relation,
        )
    if gap is None and steps is None:
        return Verdict(
            "unknown", pct, steps, pred.predicted_move, pred.compat_score,
            pred.harmonic_relation,
        )
    rough = (gap is not None and gap > ROUGH_TEMPO) or (steps is not None and steps > ROUGH_KEY)
    return Verdict(
        "rough" if rough else "smooth",
        pct,
        steps,
        pred.predicted_move,
        pred.compat_score,
        pred.harmonic_relation,
    )


def needs_work(verdict: Verdict) -> bool:
    return verdict.verdict in ("rough", "you said no")


def _leg(a: Fact, x: Fact) -> float | None:
    gap = tempo_gap(a.get("bpm"), x.get("bpm"))
    steps = key_steps(a.get("key"), x.get("key"))
    if gap is None:
        return None
    return gap + 0.02 * (steps if steps is not None else 3)


def bridges(a: int, b: int, songs: Iterable[Mapping[str, Any]], facts: Mapping[int, Fact],
            rated_no: set[tuple[int, int]], *, leave_out: Iterable[int] = (),
            most: int = BRIDGES) -> list[int]:
    """Songs that sit well between song `a` and song `b`, best first: each leg closer than the
    jump it replaces, never a song marked never play or set aside, never one that makes a pair
    the member rated no with either side, never one in `leave_out`."""
    fa, fb = facts.get(a) or {}, facts.get(b) or {}
    direct = _leg(fa, fb)
    skip = {a, b, *leave_out}
    ranked: list[tuple[float, int]] = []
    for song in songs:
        sid = int(song["id"])
        if sid in skip or song.get("never") or song.get("set_aside"):
            continue
        if pair(a, sid) in rated_no or pair(sid, b) in rated_no:
            continue
        fx = facts.get(sid) or {}
        into, out = _leg(fa, fx), _leg(fx, fb)
        if into is None or out is None:
            continue
        if direct is not None and max(into, out) >= direct:
            continue
        ranked.append((into + out, sid))
    ranked.sort()
    return [sid for _score, sid in ranked[:max(0, most)]]


def _lift(fact: Fact) -> float | None:
    """How much a song lifts a room: its measured energy, else its tempo as a stand-in."""
    energy = fact.get("energy")
    if isinstance(energy, int | float):
        return float(energy)
    bpm = fact.get("bpm")
    return float(bpm) / 200.0 if isinstance(bpm, int | float) and bpm > 0 else None


def steer(start: int, direction: str, pool: Sequence[Mapping[str, Any]],
          facts: Mapping[int, Fact], rated_no: set[tuple[int, int]], *, count: int,
          leave_out: Iterable[int] = ()) -> list[int]:
    """The next `count` songs after `start`, each a small step in `direction` ("lift", "hold"
    or "calm") from the one before: close in tempo and key, never a pair rated no, never a song
    marked never play or set aside, never one in `leave_out`."""
    want = {"lift": 1.0, "hold": 0.0, "calm": -1.0}.get(direction, 0.0)
    used = {start, *leave_out}
    chosen: list[int] = []
    current = start
    for _ in range(max(0, count)):
        here = facts.get(current) or {}
        level = _lift(here)
        best: tuple[float, int] | None = None
        for song in pool:
            sid = int(song["id"])
            if sid in used or song.get("never") or song.get("set_aside"):
                continue
            if pair(current, sid) in rated_no:
                continue
            fx = facts.get(sid) or {}
            leg = _leg(here, fx)
            lift = _lift(fx)
            if leg is None or lift is None or level is None:
                continue
            moved = lift - level
            if want and moved * want < -0.02:
                continue  # a step the wrong way
            score = leg + abs(moved - 0.05 * want) * 2
            if best is None or score < best[0]:
                best = (score, sid)
        if best is None:
            break
        chosen.append(best[1])
        used.add(best[1])
        current = best[1]
    return chosen


CHAPTER_NAMES = ("warm-up", "build", "peak", "cool-down")


def chapters(order: Sequence[int], minutes: Mapping[int, float | None],
             facts: Mapping[int, Fact], count: int) -> list[tuple[str, int, int]]:
    """The mix cut into `count` runs of about equal length, in play order, each named by its
    lift against the others: (name, first position, last position), positions from 1."""
    if not order:
        return []
    count = max(1, min(count, len(order)))
    lengths = [max(0.5, float(minutes.get(sid) or 3.5)) for sid in order]
    total = sum(lengths)
    cuts: list[tuple[int, int]] = []
    start, run = 0, 0.0
    for index, length in enumerate(lengths):
        run += length
        left = count - len(cuts) - 1
        if left > 0 and run >= total * (len(cuts) + 1) / count and len(order) - index - 1 >= left:
            cuts.append((start, index))
            start = index + 1
    cuts.append((start, len(order) - 1))
    lifts = []
    for first, last in cuts:
        known = [x for x in (_lift(facts.get(sid) or {}) for sid in order[first:last + 1])
                 if x is not None]
        lifts.append(sum(known) / len(known) if known else None)
    peak = max(range(len(cuts)), key=lambda i: lifts[i] if lifts[i] is not None else -1.0)
    named: list[tuple[str, int, int]] = []
    for index, (first, last) in enumerate(cuts):
        if len(cuts) == 1:
            name = "one run"
        elif index == peak and lifts[index] is not None:
            name = "peak"
        elif index == 0:
            name = "warm-up"
        elif index == len(cuts) - 1:
            name = "cool-down"
        else:
            name = "build" if index < peak else "ride"
        named.append((name, first + 1, last + 1))
    return named


__all__ = ["BRIDGES", "CHAPTER_NAMES", "ROUGH_KEY", "ROUGH_TEMPO", "Verdict", "bridges",
           "chapters", "judge", "key_steps", "needs_work", "pair", "steer", "tempo_gap"]
