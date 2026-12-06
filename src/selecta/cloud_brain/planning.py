"""What Cloud's planning routes decide, from song facts alone (ADR-0479, "one brain").

Each function takes `SongInfo`s built from stored facts and returns decisions as JSON-ready
data. Nothing is rendered or heard here: a studio renders the scripts, audits them and follows
the repair rule (docs/engineering/cloud-planning.md). The Desktop's own calls are the reference:

- `candidates` is `planner.choose.choose_transition`'s pool: `enumerate_candidates(a, b,
  move, exits=exits_after(a, leave_after))`, ranked, each as the rule's `Option`.
- `order` is the Desktop "make a mix" flow (`routes/mixes.play_vibe`): `build_vibe` over the
  songs the member hasn't ruled out, with their traits.
- `ideas` is the Desktop's idea cards (`GET /api/vibes`).

`order` learns from the workspace's own seams and the member's Good and Bad verdicts, as the
Desktop's mix build learns from its seam history (`SeamMemory`, built by the route from the seam
tables, docs/engineering/engine-store-seams.md). No word links are known (`phrases` is empty),
exactly as a Desktop library without them. With `cloud.harmonic_answers_shape_mixes` the memory
also holds the member's Yes and No on Harmonic matches (`cloud_brain.chord_answers`), which
`order` and `pool` follow (`planner_core.chord_answers`); the Desktop keeps the same answers and
its planner reads none of them.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
from collections.abc import Sequence
from typing import Any

from selecta.analysis.song import SongInfo
from selecta.planner_core.choose import (
    Candidate,
    enumerate_candidates,
    exits_after,
    fallback_candidate,
    styles_for_language,
)
from selecta.planner_core.first_listen import seam_strengths, strong_opening
from selecta.planner_core.memory import SeamMemory
from selecta.planner_core.recipes import all_recipes
from selecta.planner_core.repair import MAX_REPAIRS, RULE_SCHEMA, Option
from selecta.planner_core.vibes import (
    MIN_SONGS,
    build_vibe,
    candidate_vibes,
    describe,
    eligible,
    needs_lyrics,
    resolve_vibe,
    traits_of,
)

MAX_OPTIONS = 300
"""Ranked options listed for one pair. Eight exits, ten entries and every move rarely give more,
and the rule only ever renders a handful of them."""

SCRIPTED = 8
"""Options sent with their script by default: the rule renders at most `MAX_REPAIRS` + 1 takes
(the first and four repairs) and steps over options whose recipe builds no script, so the first
eight cover a loop that walks in rank order with three to spare. The rule can jump down the list
(another move after a failure), so any other option's script is asked for by its index."""

MAX_SCRIPTED = 16
MAX_ORDER_SONGS = 120
"""Upper bound on songs whose per-bar feature arrays are read into a single planning call."""

MAX_COUNT = 100  # the Desktop build's own limit (`routes/mixes.play_vibe`)


class PlanningRefused(ValueError):
    """A plan that can't be made from these songs, with a stable code and plain words."""

    def __init__(self, code: str, message: str, **extra: Any) -> None:
        super().__init__(message)
        self.code, self.message, self.extra = code, message, extra

    def detail(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message, **self.extra}


def moves() -> tuple[str, ...]:
    """The moves a pair may be asked for by name: the bar-cue recipes."""
    return tuple(all_recipes())


def pool(
    a: SongInfo,
    b: SongInfo,
    move: str | None = None,
    leave_after: float | None = None,
    language: str | None = None,
    memory: SeamMemory | None = None,
    *,
    used_moves: dict[str, int] | None = None,
    recent_moves: Sequence[str] | None = None,
    avoid_moves: Sequence[str] | set[str] | frozenset[str] | None = None,
    preferred_moves: Sequence[str] | set[str] | frozenset[str] | None = None,
) -> list[Candidate]:
    """The ranked candidates, as the Desktop's choose loop enumerates them, at most
    `MAX_OPTIONS`. With a transition feel (`language`) and no move named, only that feel's
    family, as the Desktop's mix build picks each move (`planner_core.beam._best_move`); a pair
    with none of the family keeps every move. When `memory` carries per-account seam ratings or
    opt-in room guest blend reactions, candidate scores are weighted by `memory.move_factor` so
    the account's engine dynamically adapts to its taste. When the member said on Harmonic
    matches that A's and B's chords line up, every option says so and the blend on their shared
    bars is offered (`planner_core.chord_answers`), unless A would leave before `leave_after`."""
    from dataclasses import replace

    from selecta.planner_core.chord_answers import leaving_after

    if move is not None and move not in all_recipes():
        raise PlanningRefused("unknown_move", "That isn't a move SelectaDJ can plan.")
    chords = memory.chords_line_up(a.id, b.id) if memory is not None else None
    with _tasting(memory):
        ranked = enumerate_candidates(
            a,
            b,
            move,
            exits=exits_after(a, leave_after),
            used_moves=used_moves,
            recent_moves=recent_moves,
            avoid_moves=frozenset(avoid_moves) if avoid_moves else None,
            preferred_moves=frozenset(preferred_moves) if preferred_moves else None,
            chords=leaving_after(chords, a, leave_after),
        )
    allowed = styles_for_language(language) if move is None and language else None
    if allowed is not None:
        ranked = [one for one in ranked if one.recipe.name in allowed] or ranked
    if memory is not None:
        adjusted: list[tuple[float, int, Candidate]] = []
        changed = False
        for idx, cand in enumerate(ranked):
            factor = memory.move_factor(a.id, b.id, cand.recipe.name)
            if factor != 1.0:
                changed = True
                # Keep an explicitly requested move playable even if previously disliked.
                effective = max(factor, 0.01) if move is not None else factor
                cand = replace(cand, score=round(cand.score * effective, 6))
            adjusted.append((cand.score, idx, cand))
        if changed:
            adjusted.sort(key=lambda item: (-item[0], item[1]))
            ranked = [item[2] for item in adjusted]
    return ranked[:MAX_OPTIONS]


def script_of(
    candidate: Candidate, a: SongInfo, b: SongInfo, leave_after: float | None = None
) -> dict | None:
    """The candidate's `TransitionScript` as JSON data, or None when its recipe builds none
    there (the rule steps over it, counting no render). A script that leaves A before
    `leave_after`, inside the transition into A, is none too (C1), as the hosted loop steps over
    it (`planner.choose.choose_transition`)."""
    from selecta.render.script_json import ScriptJsonError, to_dict

    script = candidate.recipe.make(a, b, candidate.exit_cue, candidate.entry_cue, candidate.bars)
    if script is None:
        return None
    if leave_after is not None and float(script.a_source_start) < float(leave_after):
        return None
    try:
        return to_dict(script)
    except ScriptJsonError:
        # a part no studio could name; for the rule it is the same as no script
        return None


def fingerprint(options: Sequence[Option]) -> str:
    """Names one ranked list, so a later request for one option's script can tell the list it
    was counted in from a list made from changed facts."""
    text = json.dumps([option.to_json() for option in options], sort_keys=True)
    return hashlib.sha256(text.encode()).hexdigest()


def _tasting(memory: SeamMemory | None) -> contextlib.AbstractContextManager[None]:
    """Variations chosen leaning by the workspace's ratings of them (`SeamMemory.tasting`), as
    the Desktop's studio chooses them, so a script sent to a device plays the variation the
    member's ratings lean to."""
    return memory.tasting() if memory is not None else contextlib.nullcontext()


def _entry(
    index: int,
    candidate: Candidate,
    a: SongInfo,
    b: SongInfo,
    scripted: bool,
    leave_after: float | None = None,
    memory: SeamMemory | None = None,
) -> dict:
    entry: dict[str, Any] = {
        "index": index,
        "option": Option.of(candidate).to_json(),
        "score": candidate.score,
        "reasons": list(candidate.reasons),
    }
    if scripted:
        with _tasting(memory):
            script = script_of(candidate, a, b, leave_after)
        entry["script"] = script
        entry["has_script"] = script is not None
    return entry


def candidates(
    a: SongInfo,
    b: SongInfo,
    move: str | None = None,
    leave_after: float | None = None,
    scripts: int = SCRIPTED,
    language: str | None = None,
    memory: SeamMemory | None = None,
    *,
    used_moves: dict[str, int] | None = None,
    recent_moves: Sequence[str] | None = None,
    avoid_moves: Sequence[str] | set[str] | frozenset[str] | None = None,
    preferred_moves: Sequence[str] | set[str] | frozenset[str] | None = None,
) -> dict[str, Any]:
    """Every ranked option for A into B with its score and reasons, the first `scripts` with
    their scripts, and the fallback cut with its own."""
    ranked = pool(
        a,
        b,
        move,
        leave_after,
        language,
        memory=memory,
        used_moves=used_moves,
        recent_moves=recent_moves,
        avoid_moves=avoid_moves,
        preferred_moves=preferred_moves,
    )
    options = [Option.of(candidate) for candidate in ranked]
    # the fallback leaves A where the loop may (C1) and hears the mix's moves (C3)
    safe = fallback_candidate(
        a, b, exits=exits_after(a, leave_after), used_moves=used_moves, recent_moves=recent_moves
    )
    scripts = max(0, min(int(scripts), MAX_SCRIPTED))
    return {
        "schema": RULE_SCHEMA,
        "max_repairs": MAX_REPAIRS,
        "fingerprint": fingerprint(options),
        "scripted": min(scripts, len(ranked)),
        "options": [
            _entry(index, candidate, a, b, index < scripts, leave_after, memory)
            for index, candidate in enumerate(ranked)
        ],
        "fallback": _entry(-1, safe, a, b, True, leave_after, memory),
    }


def one_script(
    a: SongInfo,
    b: SongInfo,
    index: int,
    expected: str,
    move: str | None = None,
    leave_after: float | None = None,
    language: str | None = None,
    memory: SeamMemory | None = None,
    *,
    used_moves: dict[str, int] | None = None,
    recent_moves: Sequence[str] | None = None,
    avoid_moves: Sequence[str] | set[str] | frozenset[str] | None = None,
    preferred_moves: Sequence[str] | set[str] | frozenset[str] | None = None,
) -> dict[str, Any]:
    """One option's script by its place in the list a `candidates` answer sent."""
    ranked = pool(
        a,
        b,
        move,
        leave_after,
        language,
        memory=memory,
        used_moves=used_moves,
        recent_moves=recent_moves,
        avoid_moves=avoid_moves,
        preferred_moves=preferred_moves,
    )
    if fingerprint([Option.of(candidate) for candidate in ranked]) != expected:
        raise PlanningRefused(
            "plan_changed", "These songs' facts changed since the options were sent; ask again."
        )
    if not 0 <= index < len(ranked):
        raise PlanningRefused("no_such_option", "There's no option at that place in the list.")
    return _entry(index, ranked[index], a, b, True, leave_after, memory)


def _traits(songs: list[SongInfo], years: dict[int, int] | None = None):
    return traits_of(songs, years or {})


def order(
    songs: list[SongInfo],
    idea: str = "pick",
    count: int = 12,
    start: int | None = None,
    end: int | None = None,
    language: str | None = None,
    stems: str = "sometimes",
    energy_arc: Sequence[float] | None = None,
    seed: int | None = None,
    memory: SeamMemory | None = None,
    years: dict[int, int] | None = None,
    phrases: dict[tuple[int, int], str] | None = None,
    first: bool = False,
) -> dict[str, Any]:
    """The order of a mix from these songs, as the Desktop's idea build makes it, and the move
    planned into each song after the first. `memory` is what the workspace's seams taught.
    `first`: a member's very first mix (`mixes.first_peak`), which, with no start chosen, opens
    on the song the planner would open on anyway whose hand-off it rates highest, as the
    Desktop's first build does (`planner_core.first_listen.strong_opening`)."""
    vibe = resolve_vibe(idea)
    if vibe is None:
        raise PlanningRefused("unknown_idea", "There's no mix idea by that name.")
    traits = _traits(songs, years)
    fits = eligible(vibe, songs, traits)
    if len(fits) < MIN_SONGS:
        raise PlanningRefused(
            "too_few_measured",
            f"{vibe.name} needs at least {MIN_SONGS} measured songs that suit it; "
            f"{len(fits)} of these do.",
            needs=MIN_SONGS,
            suits=[song.id for song in fits],
        )
    if first and start is None:
        openers = [song for song in fits if song.id != end]
        start = strong_opening(openers, traits, vibe.arc, energy_arc)
    try:
        with _tasting(memory):
            planned, seams = build_vibe(
                vibe,
                songs,
                traits,
                phrases or {},
                min(int(count), MAX_COUNT),
                start,
                seed=seed,
                memory=(memory or SeamMemory()).read_taste(songs),
                mix_language=language if language != "balanced" else None,
                end_id=end,
                stems=stems,
                energy_arc=energy_arc,
            )
    except ValueError as problem:
        raise PlanningRefused("cannot_plan", str(problem)) from problem
    # how the planner rates each hand-off it planned (first_listen.py), for the first-listen recap
    strengths = seam_strengths([item.song for item in planned])
    steps = [
        {
            "from": before.song.id,
            "to": item.song.id,
            "move": seams.get(item.song.id, {}).get("move"),
            "transition": item.transition,
            "reason": item.reason,
            "score": strength["score"],
        }
        for before, item, strength in zip(planned, planned[1:], strengths, strict=False)
    ]
    return {
        "idea": vibe.key,
        "name": vibe.name,
        "order": [item.song.id for item in planned],
        "steps": steps,
    }


def ideas(
    songs: list[SongInfo],
    language: str | None = None,
    years: dict[int, int] | None = None,
) -> list[dict[str, Any]]:
    """The idea cards these songs support, as the Desktop shows them."""
    traits = _traits(songs, years)
    chosen = language if language != "balanced" else None
    candidates = candidate_vibes(songs, traits)
    if not any(song.lines for song in songs):
        # Cloud fetches no lyrics (T-20261125-9d62), so unless a device sent some, an idea chosen
        # by lyric themes or hooks matches nothing however many songs are added. On staging
        # 2026-11-29 a library of 36 analysed songs was told "Getting ready needs 6 more":
        # a card that can never come true is left out instead.
        candidates = tuple(vibe for vibe in candidates if not needs_lyrics(vibe))
    return [describe(vibe, songs, traits, chosen) for vibe in candidates]


__all__ = [
    "MAX_OPTIONS",
    "MAX_ORDER_SONGS",
    "SCRIPTED",
    "PlanningRefused",
    "candidates",
    "fingerprint",
    "ideas",
    "moves",
    "one_script",
    "order",
    "pool",
    "script_of",
]
