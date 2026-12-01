"""Render and audit the transition the planner core ranks first, and repair it until one passes.

The deciding lives in `selecta.planner_core`: `choose` ranks the candidates and `repair` says what
to try after each take. This is the Desktop studio's half: it renders, audits, hands the audit's
numbers to the rule and does what it says. Everything the core decides stays importable from here.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field, replace

from selecta.analysis.song import Cue, SongInfo
from selecta.audit.checks import AuditReport, audit, audit_facts
from selecta.planner_core.choose import (
    _BLEND_BARS_BY_FAMILY,
    BLEND_MAX_GAP,
    BLEND_MIN_CONFIDENCE,
    HOOK_IN_FADE_PENALTY,
    LEVEL_FALL_FREE_DB,
    LEVEL_RISE_FREE_DB,
    SHORT_OVERLAP_BARS,
    SHORT_OVERLAP_COST,
    Candidate,
    _energy_step,
    _hook_in_fade,
    _key,
    _key_penalty,
    _lengths_for,
    _level_term,
    _predicted_clash,
    _score,
    _style_fit,
    _tempo_free_landing,
    _vocal_clash_seconds,
    enumerate_candidates,
    fallback_candidate,
    styles_for_language,
    tempo_gap,
)
from selecta.planner_core.chord_answers import Lined
from selecta.planner_core.repair import ACCEPT, MAX_REPAIRS, TRY, Attempted, Option, next_step
from selecta.render.engine import Rendered, SongCache, render

__all__ = [
    "BLEND_MAX_GAP",
    "BLEND_MIN_CONFIDENCE",
    "HOOK_IN_FADE_PENALTY",
    "LEVEL_FALL_FREE_DB",
    "LEVEL_RISE_FREE_DB",
    "MAX_REPAIRS",
    "SHORT_OVERLAP_BARS",
    "SHORT_OVERLAP_COST",
    "_BLEND_BARS_BY_FAMILY",
    "Attempt",
    "Candidate",
    "Choice",
    "_energy_step",
    "_hook_in_fade",
    "_key",
    "_key_penalty",
    "_lengths_for",
    "_level_term",
    "_predicted_clash",
    "_score",
    "_style_fit",
    "_tempo_free_landing",
    "_vocal_clash_seconds",
    "choose_transition",
    "enumerate_candidates",
    "fallback_candidate",
    "styles_for_language",
    "tempo_gap",
]


@dataclass
class Attempt:
    candidate: Candidate
    report: AuditReport | None


@dataclass
class Choice:
    rendered: Rendered
    report: AuditReport
    candidate: Candidate
    attempts: list[Attempt] = field(default_factory=list)
    fell_back: bool = False


_HARD_FAILURES = frozenset({"beat_alignment", "clipping", "silence", "vocal_clash"})


def choose_transition(
    a: SongInfo,
    b: SongInfo,
    style: str | None = None,
    cache: SongCache | None = None,
    max_repairs: int = MAX_REPAIRS,
    exits: list[Cue] | None = None,
    *,
    used_moves: dict[str, int] | None = None,
    recent_moves: Sequence[str] | None = None,
    avoid_moves: set[str] | frozenset[str] | None = None,
    preferred_moves: set[str] | frozenset[str] | None = None,
    chords: Lined | None = None,
    render_fn=None,
) -> Choice:
    """`chords`: the bars A and B share when the member said their chords line up
    (`planner_core.chord_answers`), so the blend on them is among the takes."""
    cache = cache or SongCache()
    do_render = render_fn or render
    pool = enumerate_candidates(
        a,
        b,
        style,
        exits=exits,
        used_moves=used_moves,
        recent_moves=recent_moves,
        avoid_moves=avoid_moves,
        preferred_moves=preferred_moves,
        chords=chords,
    )
    options = [Option.of(candidate) for candidate in pool]
    attempts: list[Attempt] = []
    heard: list[Attempted] = []
    best_near_miss: tuple[int, Rendered, AuditReport, Candidate] | None = None
    step = next_step(options, heard, max_repairs)
    while step.action == TRY:
        candidate = pool[step.option]
        script = candidate.recipe.make(
            a, b, candidate.exit_cue, candidate.entry_cue, candidate.bars
        )
        if script is None:
            attempts.append(Attempt(candidate, None))
            heard.append(Attempted(step.option))
        else:
            rendered = do_render(script, cache)
            report = audit(rendered)
            attempts.append(Attempt(candidate, report))
            heard.append(Attempted(step.option, audit_facts(report)))
            fail_names = {getattr(c, "name", "") for c in report.failures}
            fail_count = len(report.failures)
            if (
                not report.passed
                and fail_count == 1
                and not (fail_names & _HARD_FAILURES)
                and best_near_miss is None
            ):
                best_near_miss = (fail_count, rendered, report, candidate)
        step = next_step(options, heard, max_repairs)
        if step.action == ACCEPT:
            return Choice(rendered, report, candidate, attempts)

    safe = fallback_candidate(a, b)
    script = safe.recipe.make(a, b, safe.exit_cue, safe.entry_cue, safe.bars)
    rendered = do_render(script, cache)
    report = audit(rendered)
    if not report.passed and best_near_miss is not None:
        _, held_rendered, held_report, held_candidate = best_near_miss
        return Choice(held_rendered, held_report, held_candidate, attempts, fell_back=True)
    return Choice(rendered, report, replace(safe), attempts, fell_back=True)
