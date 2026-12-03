"""A hosted seam chosen by the planner core, the Desktop's own loop (`cloud.hosted_brain`).

With the flag on, the server marks a `seam.render` job `"brain": "core"` and each side carries
the facts the engine store holds beyond the analysis file: the member's tempo and key correction
and the song's lyrics, if a device found them (`hosted_brain.side_facts`). The worker then:

- builds each `SongInfo` with `analysis.song.build_song`, the same function
  `engine_store.songs.load_song` uses, from the analysis arrays the song's facts were kept from;
- runs `planner.choose.choose_transition`: `planner_core.choose.enumerate_candidates`, then
  render, audit and `planner_core.repair.next_step` until a take is accepted, at most
  `MAX_REPAIRS` + 1 takes, then the fallback cut. Every take shares one `SongCache`, so each
  song is decoded once per job.

Stems (`cloud.hosted_stems`): when the server marked the seam's mix context
(`hosted_stems.with_stems`), the loop runs with `analysis.vocal_sense` on, as the
Desktop does: a song without lyrics can earn a blend longer than 4 bars, and the audit hears
who is singing in the bars it placed, splitting just those stretches with Spleeter in this
process (`stems.separate_window` splits with Spleeter in cloud mode). A seam asked for as a vocal
ride (with lyrics a device found) or as intertwined stems is then made by the Desktop's own seam
maker first (`seam_making`), and the planner's choice is kept when it can't be made or doesn't
pass. Word moves still need the lyric aligner, which the worker does not carry. Unmarked, the
loop runs with `analysis.vocal_sense` bound off: moves that need vocal information are skipped,
and a blend longer than 4 bars is only offered when both songs' vocals are known from lyrics,
the planner core's own rule for songs whose vocals are unknown (`enumerate_candidates`).

Worst case per seam: 5 takes and 1 fallback cut, 6 renders (the older path, `engine_seams`,
could render 5 moves at 4 placements each, with a beat-tightening re-render each, and then the
cut's own loop: up to 46).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np

from selecta.analysis.song import SongInfo
from selecta.planner_core.chord_answers import Lined
from selecta.render.engine import SongCache
from selecta.seam_kinds import MOVES, STEM_MOVES
from selecta.workers.context import InputInvalid
from selecta.workers.engine_seams import Take

ENGINE = "planner-core"
MARK = "core"
HOSTED_STEM_MOVES = frozenset(
    {"vocal_ride", "stem_intertwine", "stem_arrange", "mashup", "acapella_out"}
)
"""Stem moves a hosted seam with stems can make (explicitly or via `planner.auto_stems`)."""
BAR_NAMES = ("energy_bars", "low_share_bars", "rms_db_bars", "chroma_bars", "mfcc_bars")


def facts_of(side: Mapping[str, Any]) -> dict[str, Any]:
    """The extra facts a side carries: `correction` ({bpm, camelot}) and `lyric` ({status,
    synced}), each None when there is none."""
    facts = side.get("facts") if isinstance(side.get("facts"), Mapping) else {}
    correction = facts.get("correction") if isinstance(facts.get("correction"), Mapping) else None
    lyric = facts.get("lyric") if isinstance(facts.get("lyric"), Mapping) else None
    return {"correction": dict(correction) if correction else None,
            "lyric": dict(lyric) if lyric else None}


def hash_part(
    a_side: Mapping[str, Any],
    b_side: Mapping[str, Any],
    mix_context: Mapping[str, Any] | None = None,
    craft: str | None = None,
) -> dict[str, str]:
    """What a core seam adds to its input hash: the mark, a digest of both sides' extra facts,
    and (only when present) a digest of surrounding mix context so older seams stay found.

    `craft`: the flags that change what a seam sounds like, where they differ from the build's
    (`planner_core.moves.craft_salt`, C7); the server's own when None. Added only when not empty,
    so a seam made with the shipped flags keeps its hash. The server puts it in the job
    (`input_ref["craft"]`) and the worker hashes with that, so the two always agree."""
    text = json.dumps([facts_of(a_side), facts_of(b_side)], sort_keys=True)
    part = {"brain": MARK, "facts": hashlib.sha256(text.encode()).hexdigest()}
    if mix_context:
        ctx_text = json.dumps(dict(mix_context), sort_keys=True)
        part["context"] = hashlib.sha256(ctx_text.encode()).hexdigest()
    if craft is None:
        from selecta.planner_core.moves import craft_salt

        craft = craft_salt()
    if craft:
        part["craft"] = craft
    return part


def song_from_facts(
    analysis: Path, audio_path: Path, song_id: int, side: Mapping[str, Any]
) -> SongInfo:
    """A `SongInfo` as the engine store builds one (`build_song`), from a hosted analysis file
    and the side's correction and lyrics. Path is the worker's normalised copy of the upload."""
    from selecta.analysis.song import build_song, song_arrays

    try:
        with np.load(analysis) as data:
            summary = json.loads(str(data["summary"]))
            wanted = set(song_arrays())
            features = {
                "beats": data["beats"].astype(np.float64),
                "bar_starts": data["bar_starts"].astype(np.int32),
                **{name: data[name].astype(np.float32) for name in BAR_NAMES},
                **{name: data[name].astype(np.float32)
                   for name in (
                       "pattern_bars",
                       "swing_bars",
                       "vocal_bars",
                       "keyness_bars",
                       "centroid_bars",
                       "sub_bass_bars",
                   )
                   if name in data.files and name in wanted},
            }
    except (OSError, ValueError, KeyError) as error:
        raise InputInvalid("An analysis file is unreadable.") from error
    genre = side.get("genre") if isinstance(side.get("genre"), str) else None
    row = {
        "id": song_id, "path": str(audio_path),
        "artist": str(side.get("artist") or "Unknown artist"),
        "title": str(side.get("title") or "Untitled"), "genre": genre,
        "duration": float(summary["duration"]), "bpm": summary["bpm"],
        "constant_tempo": summary["constant_tempo"],
        "grid_confidence": summary["grid_confidence"],
        "beats_per_bar": summary["beats_per_bar"], "camelot": summary["camelot"],
        "key_confidence": summary["key_confidence"], "lufs": summary["lufs"],
        "peak_db": summary["peak_db"], "energy": summary["energy"],
        "sections": json.dumps(summary["sections"]),
    }
    extra = facts_of(side)
    correction = extra["correction"]
    if correction is not None:
        correction = {"bpm": correction.get("bpm"), "camelot": correction.get("camelot")}
    lyric = extra["lyric"]
    if lyric is not None:
        lyric = {"status": lyric.get("status"), "synced": lyric.get("synced")}
    return build_song(row, features, lyric, correction)


def _all_flags_with(changes: Mapping[str, bool]) -> dict[str, bool]:
    """Every flag as this job sees it now (the runner binds the account's answers), changed."""
    from selecta import flags

    return {**{flag_id: flags.on(flag_id) for flag_id in flags.effective()}, **changes}


def core_seam(
    a: SongInfo,
    b: SongInfo,
    style: str | None = None,
    *,
    cache: SongCache | None = None,
    leave_after: float | None = None,
    used_moves: Mapping[str, int] | None = None,
    recent_moves: Sequence[str] | None = None,
    avoid_moves: set[str] | frozenset[str] | None = None,
    preferred_moves: set[str] | frozenset[str] | None = None,
    chords: Lined | None = None,
    key_move: bool = False,
    stems: bool = False,
    render_fn=None,
) -> Take:
    """The planner core's choice for this pair (module notes), receiving surrounding mix context
    (move variety, ratings memory, ``leave_after``, and the bars the two share when the member
    said their chords line up) so hosted seams match the Cloud planner's own choice. `key_move`
    is the context's word that B may be moved to meet A (`cloud.key_moved_blend`): the job's
    hash is made from the context, so the context decides, not this worker's own flags; so
    does `stems`, the server's mark that this seam may split stems (module notes)."""
    from selecta import flags
    from selecta.planner.choose import choose_transition, enumerate_candidates
    from selecta.planner_core.choose import exits_after
    from selecta.planner_core.chord_answers import KEY_FLAG, leaving_after
    from selecta.planner_core.recipes import all_recipes

    cache = cache or SongCache()
    exits = exits_after(a, leave_after)
    chords = leaving_after(chords, a, leave_after)
    used_dict = dict(used_moves) if used_moves else None
    with flags.bound(_all_flags_with({"analysis.vocal_sense": stems, KEY_FLAG: key_move})):
        made: Take | list[dict] | None = None
        if stems and style in HOSTED_STEM_MOVES:
            made = _stem_take(a, b, style, cache, leave_after)
        elif (
            stems
            and style is None
            and flags.on("planner.auto_stems")
            and render_fn is None
        ):
            auto_stem = _pick_auto_stem_move(
                a, b, used_dict, recent_moves, avoid_moves, preferred_moves
            )
            if auto_stem is not None:
                made = _stem_take(a, b, auto_stem, cache, leave_after)
        if isinstance(made, Take):
            return made
        asked = style if style in all_recipes() else None
        if asked is not None and not enumerate_candidates(
            a, b, asked, exits=exits, chords=chords
        ):
            asked = None
        choice = choose_transition(
            a,
            b,
            asked,
            cache=cache,
            exits=exits,
            used_moves=used_dict,
            recent_moves=tuple(recent_moves) if recent_moves else None,
            avoid_moves=avoid_moves,
            preferred_moves=preferred_moves,
            chords=chords,
            render_fn=render_fn,
        )
        # Vocal-overlap / fallback rescue: if auto planning fell back to cut_on_one and stems are
        # available, try a stem transition before settling for a dry cut.
        if (
            stems
            and style is None
            and render_fn is None
            and flags.on("planner.auto_stems")
            and (choice.fell_back or choice.candidate.recipe.name == "cut_on_one")
            and made is None
        ):
            rescue_move = _pick_auto_stem_move(
                a, b, used_dict, recent_moves, avoid_moves, preferred_moves, rescue=True
            )
            if rescue_move is not None:
                rescued = _stem_take(a, b, rescue_move, cache, leave_after)
                if isinstance(rescued, Take):
                    return rescued
                if rescued:
                    made = rescued
    tried = [*(made or []), *(
        {"move": attempt.candidate.recipe.name,
         "why": "no script there" if attempt.report is None
         else ", ".join(check.name for check in attempt.report.failures)}
        for attempt in choice.attempts
        if attempt.report is None or not attempt.report.passed
    )]
    skipped = sorted((STEM_MOVES - (HOSTED_STEM_MOVES if stems else frozenset())) & set(MOVES))
    why = "; ".join(choice.candidate.reasons)
    return Take(choice.rendered, choice.report, choice.candidate.recipe.name, why,
                choice.fell_back, tried, skipped)


def _pick_auto_stem_move(
    a: SongInfo,
    b: SongInfo,
    used_moves: Mapping[str, int] | None,
    recent_moves: Sequence[str] | None,
    avoid_moves: set[str] | frozenset[str] | None,
    preferred_moves: set[str] | frozenset[str] | None,
    *,
    rescue: bool = False,
) -> str | None:
    """Selectively pick a hosted Spleeter stem move in auto mode when it genuinely elevates the
    seam (requested by Lucy's `preferred_moves`, vocal-overlap rescue, or up to ~35% creative
    stem moments per mix without repeating back-to-back)."""
    from selecta.analysis.key import camelot_distance
    from selecta.planner_core.fit import folded_gap
    from selecta.planner_core.moves import move_on

    avoid = avoid_moves or frozenset()
    preferred = preferred_moves or frozenset()
    recent = tuple(recent_moves or ())
    used = used_moves or {}

    if a.beats_per_bar != b.beats_per_bar or min(a.grid_confidence, b.grid_confidence) < 0.72:
        return None
    gap = folded_gap(a, b)
    if gap > 0.045:
        return None
    if camelot_distance(a.camelot, b.camelot) > 3:
        return None

    # Honor explicit creative stem hints from Lucy or steering first
    for name in ("vocal_ride", "stem_intertwine", "stem_arrange"):
        if name in preferred and name not in avoid and move_on(name):
            return name

    # Enforce selective budget (max ~35% of mix seams, never two stem moves back-to-back)
    if not rescue:
        if recent and recent[-1] in HOSTED_STEM_MOVES:
            return None
        total = sum(int(v) for v in used.values()) or len(recent)
        stem_used = sum(int(used.get(m, 0)) for m in HOSTED_STEM_MOVES)
        if not used and recent:
            stem_used = sum(1 for m in recent if m in HOSTED_STEM_MOVES)
        # Wait until at least 1 normal seam has played unless rescuing, and cap share at 35%
        if total == 0 or (stem_used + 1) / (total + 1) > 0.35:
            return None

    # Rank candidate stem moves by the pair's acoustic anatomy
    order: list[str] = []
    if a.has_vocal_signal() or b.has_vocal_signal():
        order.append("vocal_ride")
    if gap <= 0.03 and camelot_distance(a.camelot, b.camelot) <= 2:
        order.append("stem_intertwine")
    order.append("stem_arrange")
    for name in ("vocal_ride", "stem_intertwine", "stem_arrange"):
        if name not in order:
            order.append(name)

    for name in order:
        if name in avoid or not move_on(name):
            continue
        if recent and recent[-1] == name and not rescue:
            continue
        return name
    return None


def _stem_take(a: SongInfo, b: SongInfo, style: str | None, cache: SongCache,
               leave_after: float | None) -> Take | list[dict] | None:
    """A stem move asked for by name, made by the Desktop's seam maker: the take when it passes,
    else what was tried (for the result), else None when no stem move was asked for."""
    if style not in HOSTED_STEM_MOVES:
        return None
    from selecta.config import Settings, default_home
    from selecta.seam_kinds import CannotRender, SeamRequest
    from selecta.seam_making import _stem_render

    request = SeamRequest(a.id, b.id, style, leave_after=leave_after)
    try:
        rendered, report, why = _stem_render(Settings(home=default_home()), None, request, a, b,
                                             cache)
    except CannotRender as problem:
        return [{"move": style, "why": str(problem)}]
    if not report.passed:
        return [{"move": style, "why": ", ".join(check.name for check in report.failures)}]
    skipped = sorted((STEM_MOVES - HOSTED_STEM_MOVES) & set(MOVES))
    return Take(rendered, report, style, why, False, [], skipped)


def renders_at_most() -> int:
    """The most renders one core seam can make: every take the rule allows, and the cut."""
    from selecta.planner_core.repair import MAX_REPAIRS

    return MAX_REPAIRS + 1 + 1


__all__ = ["ENGINE", "HOSTED_STEM_MOVES", "MARK", "core_seam", "facts_of", "hash_part",
           "renders_at_most", "song_from_facts"]
