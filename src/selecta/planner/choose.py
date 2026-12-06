"""Render and audit the transition the planner core ranks first, and repair it until one passes.

The deciding lives in `selecta.planner_core`: `choose` ranks the candidates and `repair` says what
to try after each take. This is the Desktop studio's half: it renders, audits, hands the audit's
numbers to the rule and does what it says. Everything the core decides stays importable from here.
"""

from __future__ import annotations

import time
from collections.abc import Sequence
from dataclasses import dataclass, field, replace

from selecta.analysis.song import Cue, SongInfo
from selecta.audit.checks import AuditReport, audit, audit_facts, beat_offset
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
from selecta.planner_core.heard import heard_seam
from selecta.planner_core.repair import (
    ACCEPT,
    MAX_REPAIRS,
    TIGHTEN,
    TRY,
    Attempted,
    Option,
    good_enough,
    next_step,
    take_step,
)
from selecta.render.engine import Rendered, SongCache, lacking, render
from selecta.render.script import Warp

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
    "heard_seam",
    "styles_for_language",
    "tempo_gap",
    "too_soon",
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


_ALWAYS_HARD_FAILURES = frozenset({
    "beat_alignment",
    "true peak",
    "true_peak",
    "quiet time",
    "quiet_time",
    "vocal overlap",
    "vocal_overlap",
})


def _has_hard_failure(report: AuditReport) -> bool:
    """True if any failure is a genuine safety/trainwreck defect (clipping, vocal clash, dead air,
    or severe off-beat drift > 40 ms). Syncopated Afrobeats/live percussion in 20..40 ms stays
    eligible as a near miss, matching `planner_core.repair.NEAR_MISS`."""
    for check in report.failures:
        name = getattr(check, "name", "")
        if name in _ALWAYS_HARD_FAILURES:
            return True
        if name == "beat alignment":
            val = float(getattr(check, "value", 0.0) or 0.0)
            lim = float(getattr(check, "limit", 20.0) or 20.0)
            if val > lim + 20.0:
                return True
    return False


def _tighten_rendered(
    rendered: Rendered,
    report: AuditReport,
    do_render,
    cache: SongCache,
) -> tuple[Rendered, AuditReport]:
    """Mirror Desktop `seam_making.tighten_beats` & Browser `seamMaker.ts`: when beats miss by a
    steady measurable offset, shift B (and any part following B) by `-offset`, re-render once, and
    keep whichever take is closer to passing."""
    first_facts = audit_facts(report)
    if take_step(first_facts).action != TIGHTEN or getattr(rendered, "audio", None) is None:
        return rendered, report
    offset = beat_offset(rendered)
    if offset is None:
        return rendered, report
    script = rendered.script
    b_shifted = replace(script.b, warp=Warp(script.b.warp.output, script.b.warp.source - offset))
    extras_shifted = [
        replace(part, warp=Warp(part.warp.output, part.warp.source - offset))
        if part.follows_b
        else part
        for part in script.extras
    ]
    nudged = replace(script, b=b_shifted, extras=extras_shifted)
    second_rendered = do_render(nudged, cache)
    second_report = audit(second_rendered)
    if take_step(first_facts, audit_facts(second_report)).take == 1:
        return second_rendered, second_report
    return rendered, report


def _shape_rescue(
    rendered: Rendered,
    report: AuditReport,
    do_render,
    cache: SongCache,
) -> tuple[Rendered, AuditReport]:
    """Active shaping feedback: when a beatmatched blend fails only `low end clash` or `harmony`
    (with no hard beat/vocal/peak failure), tighten the bass crossover dip and add a deeper
    outgoing mid-band carve and re-render once before giving up on the blend."""
    from selecta import flags
    from selecta.render.script import Curve

    if report.passed or not flags.on("planner.move_shaping"):
        return rendered, report
    fail_names = {getattr(c, "name", "") for c in report.failures}
    if not (fail_names <= {"low end clash", "harmony"}) or not fail_names:
        return rendered, report
    script = rendered.script
    if not script.expects_beats_aligned or "swap" not in script.meta:
        return rendered, report
    start, end = script.overlap
    swap = float(script.meta["swap"])
    beat = float(script.meta.get("period") or 0.5)
    half = beat * 0.45
    a_part = script.a
    b_part = script.b
    if "low end clash" in fail_names:
        a_part = replace(a_part, low=Curve([(swap - half, 1.0), (swap, 0.45), (swap + half, 0.0)]))
        b_part = replace(b_part, low=Curve([(swap - half, 0.0), (swap, 0.45), (swap + half, 1.0)]))
    if "harmony" in fail_names:
        ramp = max((swap - start) * 0.3, 0.25)
        a_part = replace(a_part, mid=Curve([(start, 1.0), (start + ramp, 0.68), (end, 0.68)]))
    rescued_script = replace(script, a=a_part, b=b_part)
    second_rendered = do_render(rescued_script, cache)
    second_report = audit(second_rendered)
    first_facts = audit_facts(report)
    if take_step(first_facts, audit_facts(second_report)).take == 1:
        return second_rendered, second_report
    return rendered, report


def too_soon(script, leave_after: float | None) -> bool:
    """Whether a script leaves A before `leave_after`, the second the transition into A ends:
    the two transitions would overlap, so a player could only drop one (C1). A take that names
    no start (no script) is not said to start early."""
    start = getattr(script, "a_source_start", None)
    return leave_after is not None and start is not None and float(start) < float(leave_after)


def _out_of_time(deadline: float | None) -> bool:
    return deadline is not None and time.monotonic() >= deadline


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
    leave_after: float | None = None,
    deadline: float | None = None,
) -> Choice:
    """`chords`: the bars A and B share when the member said their chords line up
    (`planner_core.chord_answers`), so the blend on them is among the takes.

    `leave_after`: the second the transition into A ends. A take whose script leaves A before it
    is stepped over as one with no script (C1), and the fallback is looked for among `exits`; the
    caller says what to do when even the fallback leaves too soon (`too_soon`). `deadline`: the
    `time.monotonic()` second after which no new take or second render starts (a hosted seam's
    render budget, C9); the loop then settles with what it has, a cut at worst."""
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
    best_near_miss: tuple[tuple[int, int, float], Rendered, AuditReport, Candidate] | None = None
    step = next_step(options, heard, max_repairs)
    while step.action == TRY and not _out_of_time(deadline):
        candidate = pool[step.option]
        script = candidate.recipe.make(
            a, b, candidate.exit_cue, candidate.entry_cue, candidate.bars
        )
        if (
            script is None
            or (render_fn is None and lacking(script))
            or too_soon(script, leave_after)
        ):
            # a script needing an effect this engine doesn't play, or leaving A before the
            # transition into it ends, is stepped over as no script
            attempts.append(Attempt(candidate, None))
            heard.append(Attempted(step.option))
        else:
            rendered = do_render(script, cache)
            report = audit(rendered)
            if not _out_of_time(deadline):
                rendered, report = _tighten_rendered(rendered, report, do_render, cache)
            if not _out_of_time(deadline):
                rendered, report = _shape_rescue(rendered, report, do_render, cache)
            facts = audit_facts(report)
            attempts.append(Attempt(candidate, report))
            heard.append(Attempted(step.option, facts))
            if (
                not report.passed
                and candidate.recipe.name != "cut_on_one"
                and not _has_hard_failure(report)
            ):
                near = good_enough(facts)
                fail_count = len(report.failures)
                overshoot = sum(
                    max(0.0, float(getattr(c, "value", 0.0)) - float(getattr(c, "limit", 0.0)))
                    for c in report.failures
                )
                rank = (0 if near else 1, fail_count, overshoot)
                if best_near_miss is None or rank < best_near_miss[0]:
                    best_near_miss = (rank, rendered, report, candidate)
        step = next_step(options, heard, max_repairs)
        if step.action == ACCEPT:
            return Choice(rendered, report, candidate, attempts)

    failed_moves = frozenset(
        att.candidate.recipe.name
        for att in attempts
        if att.report is not None and not att.report.passed
    )
    safe = fallback_candidate(
        a, b, exclude=failed_moves, exits=exits, used_moves=used_moves, recent_moves=recent_moves
    )
    script = safe.recipe.make(a, b, safe.exit_cue, safe.entry_cue, safe.bars)
    rendered = do_render(script, cache)
    report = audit(rendered)
    # A near miss is only played when not even a clean cut can be had (`repair.good_enough`, C2):
    # it has to be good enough itself, and the fallback has to have failed too.
    if best_near_miss is not None and not report.passed:
        _, held_rendered, held_report, held_candidate = best_near_miss
        if good_enough(audit_facts(held_report)):
            return Choice(held_rendered, held_report, held_candidate, attempts, fell_back=True)
    return Choice(rendered, report, replace(safe), attempts, fell_back=True)
