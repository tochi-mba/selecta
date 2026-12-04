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
ride (with lyrics a device found), intertwined or arranged stems, a mashup or vocals out is then
made by the Desktop's own seam maker first (`seam_making`), and the planner's choice is kept when
it can't be made or doesn't pass; in auto mode the stem moves that suit the pair are tried in
turn (`_auto_stem_moves`). A mashup or vocals out names the stem windows it plays, which are split
before it renders (`render.sources.SeparatingResolver`), so the planner loop never renders one.
Word moves still need the lyric aligner, which the worker does not carry. Unmarked, the
loop runs with `analysis.vocal_sense` bound off: moves that need vocal information are skipped,
and a blend longer than 4 bars is only offered when both songs' vocals are known from lyrics,
the planner core's own rule for songs whose vocals are unknown (`enumerate_candidates`).

Worst case per seam: 5 takes and 1 fallback cut, each take with a beat-tightening and a shaping
re-render, and up to `AUTO_STEM_TRIES` stem moves before them (the older path, `engine_seams`,
could render 5 moves at 4 placements each, with a beat-tightening re-render each, and then the
cut's own loop: up to 46). A render budget bounds it in time (C9): no take, re-render or stem try
starts once `render_budget_s` of the job's limit has passed, and the loop settles with what it
has, a cut at worst.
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
NAMED_STEM_MOVES = frozenset({"mashup", "acapella_out"})
"""Moves whose scripts name stem windows (`seam_making.NAMED_STEM_MOVES`). Only `_stem_take`
makes them here, with the windows split first; the planner loop below never renders them, so a
seam without stems never splits any and one with stems splits them once."""
AUTO_STEM_ORDER = ("vocal_ride", "mashup", "stem_intertwine", "stem_arrange", "acapella_out")
"""The order auto mode tries stem moves in when the pair suits more than one."""
AUTO_STEM_TRIES = 3
"""At most this many stem moves are tried for one auto seam before the planner's own choice, and
fewer when the seam's render budget runs short (`STEM_TRY_S`)."""
RENDER_BUDGET_SHARE = 0.6
"""The share of a seam job's time limit (`work.catalogue`, 600 s) its takes may start in (C9): a
take started later is not started, so the last one, the cut and the upload still fit."""
STEM_TRY_S = 90.0
"""What one stem move's try may take, its stems split first: one starts only with this much of
the budget left, and `PLANNER_RESERVE_S` more for the planner's own loop after it."""
PLANNER_RESERVE_S = 90.0
TOO_SOON = ("This transition would start before the one into this song ends, so the two songs "
            "play straight through here.")
"""Why a seam that can't leave A after the transition into it ends is not used (C1)."""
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
    tone: str | None = None,
) -> dict[str, str]:
    """What a core seam adds to its input hash: the mark, a digest of both sides' extra facts,
    and (only when present) a digest of surrounding mix context so older seams stay found.

    `craft`: the flags that change what a seam sounds like, where they differ from the build's
    (`planner_core.moves.craft_salt`, C7); the server's own when None. Added only when not empty,
    so a seam made with the shipped flags keeps its hash. The server puts it in the job
    (`input_ref["craft"]`) and the worker hashes with that, so the two always agree.

    `tone`: with `render.tone_match` on, which bar features each side's analysis holds
    (`hosted_context.tone_part`, from `config.FEATURES_REVISION`), so a seam made before a song's
    tone facts arrived, with no tone correction, is never served once they have. Added only when
    not empty, and carried in the job as `input_ref["tone"]` like the craft."""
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
    if tone:
        part["tone"] = tone
    return part


def song_from_facts(
    analysis: Path, audio_path: Path, song_id: int, side: Mapping[str, Any]
) -> SongInfo:
    """A `SongInfo` as the engine store builds one (`build_song`), from a hosted analysis file
    and the side's correction and lyrics. Path is the worker's normalised copy of the upload."""
    from selecta.analysis.song import EXTRA_BAR_ARRAYS, RHYTHM_ARRAYS, build_song, song_arrays

    try:
        with np.load(analysis) as data:
            summary = json.loads(str(data["summary"]))
            wanted = set(song_arrays())
            features = {
                "beats": data["beats"].astype(np.float64),
                "bar_starts": data["bar_starts"].astype(np.int32),
                **{name: data[name].astype(np.float32) for name in BAR_NAMES},
                **{name: data[name].astype(np.float32)
                   for name in (*RHYTHM_ARRAYS, *EXTRA_BAR_ARRAYS)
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


def render_budget_s() -> float:
    """How long after a seam job starts its takes may still start (`RENDER_BUDGET_SHARE`)."""
    from selecta.work.catalogue import lookup

    return RENDER_BUDGET_SHARE * lookup("seam.render").max_run_s


def _time_left(deadline: float | None) -> float:
    import time

    return float("inf") if deadline is None else deadline - time.monotonic()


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
    played: Sequence[Any] | None = None,
    now: float | None = None,
    deadline: float | None = None,
) -> Take:
    """The planner core's choice for this pair (module notes), receiving surrounding mix context
    (move variety, ratings memory, ``leave_after``, and the bars the two share when the member
    said their chords line up) so hosted seams match the Cloud planner's own choice. `key_move`
    is the context's word that B may be moved to meet A (`cloud.key_moved_blend`): the job's
    hash is made from the context, so the context decides, not this worker's own flags; so
    does `stems`, the server's mark that this seam may split stems (module notes).

    Every script is made inside the mix so far (`planner_core.finish.in_mix`): `played`, the
    transitions before this one as the technique ledger keeps them (`techniques.Played`), else
    the move names of `recent_moves`, and `now`, the second of the mix this one plays at. A seam
    that can't leave A after `leave_after` raises `InputInvalid` with `TOO_SOON` (C1). `deadline`
    is the `time.monotonic()` second the render budget ends (`render_budget_s`, C9)."""
    from selecta.planner_core.finish import in_mix
    from selecta.planner_core.techniques import RECENT_WINDOW

    recent = tuple(played)[-RECENT_WINDOW:] if played else tuple(recent_moves or ())[
        -RECENT_WINDOW:]
    with in_mix(recent, now):
        take = _core_take(
            a, b, style, cache=cache or SongCache(), leave_after=leave_after,
            used_moves=used_moves,
            recent_moves=tuple(recent_moves)[-RECENT_WINDOW:] if recent_moves else None,
            avoid_moves=avoid_moves, preferred_moves=preferred_moves, chords=chords,
            key_move=key_move, stems=stems, render_fn=render_fn, deadline=deadline,
        )
    from selecta.planner.choose import too_soon

    if too_soon(take.rendered.script, leave_after):
        raise InputInvalid(TOO_SOON)
    return take


def _core_take(
    a: SongInfo,
    b: SongInfo,
    style: str | None,
    *,
    cache: SongCache,
    leave_after: float | None,
    used_moves: Mapping[str, int] | None,
    recent_moves: Sequence[str] | None,
    avoid_moves: set[str] | frozenset[str] | None,
    preferred_moves: set[str] | frozenset[str] | None,
    chords: Lined | None,
    key_move: bool,
    stems: bool,
    render_fn,
    deadline: float | None,
) -> Take:
    """`core_seam`'s loop, inside the mix so far."""
    from selecta import flags
    from selecta.planner.choose import choose_transition, enumerate_candidates
    from selecta.planner_core.choose import exits_after
    from selecta.planner_core.chord_answers import KEY_FLAG, leaving_after
    from selecta.planner_core.recipes import all_recipes

    exits = exits_after(a, leave_after)
    chords = leaving_after(chords, a, leave_after)
    used_dict = dict(used_moves) if used_moves else None
    # the planner loop never renders a move whose stems would have to be split (module notes)
    planner_avoids = frozenset(avoid_moves or ()) | NAMED_STEM_MOVES
    with flags.bound(_all_flags_with({"analysis.vocal_sense": stems, KEY_FLAG: key_move})):
        made: Take | list[dict] | None = None
        if stems and style in HOSTED_STEM_MOVES:
            made = _stem_take(a, b, style, cache, leave_after, deadline)
        elif (
            stems
            and style is None
            and flags.on("planner.auto_stems")
            and render_fn is None
        ):
            auto_stems = _auto_stem_moves(
                a, b, used_dict, recent_moves, avoid_moves, preferred_moves,
                leave_after=leave_after,
            )
            if auto_stems:
                made = _stem_take(a, b, auto_stems, cache, leave_after, deadline)
        if isinstance(made, Take):
            return made
        asked = style if style in all_recipes() and style not in NAMED_STEM_MOVES else None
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
            avoid_moves=planner_avoids,
            preferred_moves=preferred_moves,
            chords=chords,
            render_fn=render_fn,
            leave_after=leave_after,
            deadline=deadline,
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
            rescue_moves = _auto_stem_moves(
                a, b, used_dict, recent_moves, avoid_moves, preferred_moves, rescue=True,
                leave_after=leave_after,
            )
            if rescue_moves:
                rescued = _stem_take(a, b, rescue_moves, cache, leave_after, deadline)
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
    """The first stem move auto mode would try for this pair (`_auto_stem_moves`), or None."""
    picks = _auto_stem_moves(
        a, b, used_moves, recent_moves, avoid_moves, preferred_moves, rescue=rescue
    )
    return picks[0] if picks else None


def _auto_stem_moves(
    a: SongInfo,
    b: SongInfo,
    used_moves: Mapping[str, int] | None,
    recent_moves: Sequence[str] | None,
    avoid_moves: set[str] | frozenset[str] | None,
    preferred_moves: set[str] | frozenset[str] | None,
    *,
    rescue: bool = False,
    leave_after: float | None = None,
) -> list[str]:
    """Hosted Spleeter stem moves worth trying in auto mode, best first, when one genuinely
    elevates the seam (asked for by Lucy's `preferred_moves`, a vocal-overlap rescue, or up to
    ~35% creative stem moments per mix, never two back to back). `_stem_take` tries them in
    order and falls through to the next when one can't be made or doesn't pass (C8): each is
    offered only when this pair can make it, so a ride needs lyrics a device found."""
    from selecta.planner_core.moves import move_on

    avoid = avoid_moves or frozenset()
    preferred = preferred_moves or frozenset()
    recent = tuple(recent_moves or ())
    used = used_moves or {}

    wanted = [name for name in AUTO_STEM_ORDER if name in preferred]
    if not rescue and not _within_budget(used, recent):
        # past the budget, only a move asked for by name is tried
        if not wanted:
            return []
    else:
        wanted += [name for name in AUTO_STEM_ORDER if name not in preferred]
    picks = []
    for name in wanted:
        if name in avoid or not move_on(name):
            continue
        if recent and recent[-1] == name and not rescue and name not in preferred:
            continue
        if _stem_move_fits(name, a, b, leave_after):
            picks.append(name)
    return picks[:AUTO_STEM_TRIES]


def _within_budget(used: Mapping[str, int], recent: Sequence[str]) -> bool:
    """A selective budget: at most ~35% of a mix's seams are stem moves, never two back to back,
    and never before one normal seam has played."""
    if recent and recent[-1] in HOSTED_STEM_MOVES:
        return False
    total = sum(int(v) for v in used.values()) or len(recent)
    stem_used = sum(int(used.get(m, 0)) for m in HOSTED_STEM_MOVES)
    if not used and recent:
        stem_used = sum(1 for m in recent if m in HOSTED_STEM_MOVES)
    return total > 0 and (stem_used + 1) / (total + 1) <= 0.35


def _shares_a_beat(a: SongInfo, b: SongInfo, gap_most: float, keys_most: int) -> bool:
    from selecta.analysis.key import camelot_distance
    from selecta.planner_core.fit import folded_gap

    return (
        a.beats_per_bar == b.beats_per_bar
        and min(a.grid_confidence, b.grid_confidence) >= 0.72
        and folded_gap(a, b) <= gap_most
        and camelot_distance(a.camelot, b.camelot) <= keys_most
    )


def _stem_move_fits(name: str, a: SongInfo, b: SongInfo, leave_after: float | None) -> bool:
    """Whether this pair can make the stem move at all, from its facts alone: the ride from the
    lyric lines a device found (a song without them has nothing to ride on), the moves the
    planner core places from its own candidates, the others from the tempo, key and grid."""
    if name == "vocal_ride":
        from selecta.planner.wordreel import ride_lines

        return _shares_a_beat(a, b, 0.045, 3) and ride_lines(a, b, leave_after) is not None
    if name == "stem_intertwine":
        return _shares_a_beat(a, b, 0.03, 2)
    if name == "stem_arrange":
        return _shares_a_beat(a, b, 0.045, 3)
    if name in NAMED_STEM_MOVES:
        from selecta.planner.choose import enumerate_candidates
        from selecta.planner_core.choose import exits_after

        return bool(enumerate_candidates(a, b, name, exits=exits_after(a, leave_after)))
    return False


def _stem_take(a: SongInfo, b: SongInfo, style: str | Sequence[str] | None, cache: SongCache,
               leave_after: float | None, deadline: float | None = None
               ) -> Take | list[dict] | None:
    """Stem moves made by the Desktop's seam maker, in turn: the first take that passes, else
    what was tried (for the result), else None when no stem move was asked for. One move asked
    for by name is the only one tried; auto mode's picks fall through in order (C8). A try
    starts only with `STEM_TRY_S` of the render budget left, and auto mode's with the planner's
    reserve as well (C9); a take that leaves A before `leave_after` is not used (C1)."""
    from selecta.planner.choose import too_soon

    named = isinstance(style, str)
    moves = [style] if style is None or named else list(style)
    moves = [move for move in moves if move in HOSTED_STEM_MOVES]
    if not moves:
        return None
    from selecta.config import Settings, default_home
    from selecta.seam_kinds import CannotRender, SeamRequest
    from selecta.seam_making import _stem_render

    settings = Settings(home=default_home())
    tried: list[dict] = []
    # a move asked for by name has nothing after it; auto mode leaves the planner its own turn
    needs = STEM_TRY_S + (0.0 if named else PLANNER_RESERVE_S)
    for move in moves:
        if _time_left(deadline) < needs:
            tried.append({"move": move, "why": "no time left to try it"})
            continue
        request = SeamRequest(a.id, b.id, move, leave_after=leave_after)
        try:
            rendered, report, why = _stem_render(settings, None, request, a, b, cache)
        except CannotRender as problem:
            tried.append({"move": move, "why": str(problem)})
            continue
        if too_soon(rendered.script, leave_after):
            tried.append({"move": move, "why": "it starts before the last transition ends"})
            continue
        if not report.passed:
            tried.append({"move": move, "why": ", ".join(c.name for c in report.failures)})
            continue
        skipped = sorted((STEM_MOVES - HOSTED_STEM_MOVES) & set(MOVES))
        return Take(rendered, report, move, why, False, tried, skipped)
    return tried


def renders_at_most() -> int:
    """The most renders one core seam can make: every take the rule allows, and the cut."""
    from selecta.planner_core.repair import MAX_REPAIRS

    return MAX_REPAIRS + 1 + 1


__all__ = ["ENGINE", "HOSTED_STEM_MOVES", "MARK", "TOO_SOON", "core_seam", "facts_of",
           "hash_part", "render_budget_s", "renders_at_most", "song_from_facts"]
