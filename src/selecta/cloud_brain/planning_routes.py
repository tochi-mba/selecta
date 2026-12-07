"""Cloud's planning routes: the planner core over the account's song facts, answers as data.

Each route reads the caller's own songs through the engine store and returns decisions; nothing
is rendered or stored. Planning is CPU work on the API process, so every route is bounded (songs
per request, options listed, scripts built) and runs in the server's thread pool, off the event
loop (FastAPI runs a plain `def` route there), and the stricter `planning` rate limit applies
(`ratelimit.STRICT`). Songs are read in one transaction (`engine_store.songs.load_songs`).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any, Literal

import sqlalchemy as sa
from fastapi import Depends, FastAPI, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy.engine import Engine

from selecta import flags
from selecta.authz.roles import WorkspaceAction
from selecta.cloud_brain import idea_songs, plan_runs, planning
from selecta.engine_store import EngineStore, facts_store
from selecta.identity.tokens import Claims
from selecta.planner_core import stop as plan_stop
from selecta.storage.artifacts import ArtifactStore

if TYPE_CHECKING:
    from selecta.taste.graph import TasteSnapshot

Language = Literal["balanced", "seamless", "punchy", "wordplay"]
Stems = Literal["never", "sometimes", "often"]
MAX_SONG_SECONDS = 2 * 3600.0
MAX_MIX_SECONDS = 100 * MAX_SONG_SECONDS
MAX_ATTEMPTS = planning.MAX_OPTIONS
MAX_FAILURES = 32


class PlayedBody(BaseModel):
    """One transition earlier in the mix, as the technique ledger keeps it
    (`planner_core.techniques.played`): its move, the techniques its script listed
    (`meta["techniques"]`) and the second of the mix it played at, when known."""

    model_config = ConfigDict(extra="forbid")

    move: str = Field(max_length=32)
    techniques: list[str] = Field(default_factory=list, max_length=16)
    at: float | None = Field(default=None, ge=0, le=MAX_MIX_SECONDS)


class PairRequest(BaseModel):
    """Song A into song B, with the Desktop seam request's constraints: a move asked for by
    name, and how long A must play before it may leave. `played` and `at` are the mix so far,
    which every script is made inside (`planner_core.finish.in_mix`): the finishing passes space
    their tricks by it (the drop lift's kill-slam, C3)."""

    model_config = ConfigDict(extra="forbid")

    a: int = Field(gt=0)
    b: int = Field(gt=0)
    move: str | None = Field(default=None, max_length=32)
    leave_after: float | None = Field(default=None, ge=0, le=MAX_SONG_SECONDS)
    # the member's transition feel (`mixes.shaping.feel`): with no move named, that feel's moves
    language: Language | None = None
    # optional mix-level variety & creative steering context (device studio & Lucy hints)
    used_moves: dict[str, int] | None = None
    recent_moves: list[str] | None = Field(default=None, max_length=32)
    avoid_moves: list[str] | None = Field(default=None, max_length=32)
    preferred_moves: list[str] | None = Field(default=None, max_length=32)
    played: list[PlayedBody] | None = Field(default=None, max_length=32)
    at: float | None = Field(default=None, ge=0, le=MAX_MIX_SECONDS)

    @model_validator(mode="after")
    def two_songs(self) -> PairRequest:
        if self.a == self.b:
            raise ValueError("a transition joins two different songs")
        return self


class CandidatesRequest(PairRequest):
    scripts: int = Field(default=planning.SCRIPTED, ge=0, le=planning.MAX_SCRIPTED)


class ScriptRequest(PairRequest):
    option: int = Field(ge=0, lt=planning.MAX_OPTIONS)
    fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")


class Check(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(max_length=64)
    value: float | dict[str, str]
    limit: float | dict[str, str]
    fix: str | None = Field(default=None, max_length=32)


class Audit(BaseModel):
    model_config = ConfigDict(extra="forbid")

    passed: bool
    failures: list[Check] = Field(default_factory=list, max_length=MAX_FAILURES)


class OptionBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    move: str = Field(max_length=32)
    bars: int = Field(ge=0, le=256)
    # every field of a `Cue`, in order: bar, time, kind, quality, vocal free bars
    exit_cue: list[Any] = Field(min_length=5, max_length=5)
    entry_cue: list[Any] = Field(min_length=5, max_length=5)
    # the semitones a key-moved blend moves B (`repair.Option.key_move`), as the options carry it
    key_move: int | None = Field(default=None, ge=-6, le=6)


class AttemptBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    option: int = Field(ge=0)
    audit: Audit | None = None


class NextStepRequest(BaseModel):
    """The ranked options and the attempts so far, as `repair.next_step` reads them."""

    model_config = ConfigDict(extra="forbid")

    options: list[OptionBody] = Field(max_length=planning.MAX_OPTIONS)
    attempts: list[AttemptBody] = Field(default_factory=list, max_length=MAX_ATTEMPTS)
    max_repairs: int = Field(default=planning.MAX_REPAIRS, ge=0, le=16)

    @model_validator(mode="after")
    def attempts_name_options(self) -> NextStepRequest:
        if any(attempt.option >= len(self.options) for attempt in self.attempts):
            raise ValueError("an attempt names an option that isn't in the list")
        return self


class TakeStepRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    first: Audit
    second: Audit | None = None


class OrderRequest(BaseModel):
    """The Desktop "make a mix" build's inputs, over a chosen set of the account's songs."""

    model_config = ConfigDict(extra="forbid")

    # None means the full eligible workspace catalogue (no client transport truncation).
    songs: list[int] | None = Field(default=None, min_length=2, max_length=idea_songs.MOST_NAMED)
    idea: str = Field(default="pick", max_length=64)
    count: int = Field(default=12, ge=1, le=planning.MAX_COUNT)
    start: int | None = None
    end: int | None = None
    language: Language | None = None
    stems: Stems = "sometimes"
    energy_arc: list[float] | None = Field(default=None, min_length=2, max_length=16)
    seed: int | None = Field(default=None, ge=0, lt=2**31)
    # Soft Rooms preference weights (song_id -> room count), never overriding musical fit.
    loved: dict[int, int] | None = None
    # a member's very first mix (mixes.first_peak): opens on its strongest hand-off when no start
    # is chosen. The site sends it only when the account's flags name mixes.first_peak as on,
    # which only an API that accepts it does (an older one answers it off in Cloud).
    first: bool = False

    @model_validator(mode="after")
    def coherent(self) -> OrderRequest:
        if self.songs is not None:
            if len(set(self.songs)) != len(self.songs):
                raise ValueError("each song may appear once")
            for name in ("start", "end"):
                chosen = getattr(self, name)
                if chosen is not None and chosen not in self.songs:
                    raise ValueError(f"the {name} song must be one of the songs")
        if self.energy_arc is not None and not all(0 <= p <= 100 for p in self.energy_arc):
            raise ValueError("energy points run from 0 to 100")
        return self


class IdeasRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    songs: list[int] | None = Field(default=None, min_length=1, max_length=idea_songs.MOST_NAMED)
    language: Language | None = None


class SuggestRequest(BaseModel):
    """Best-fit songs for a slot in a mix (`before -> candidate -> after`)."""

    model_config = ConfigDict(extra="forbid")

    before: int | None = Field(default=None, gt=0)
    after: int | None = Field(default=None, gt=0)
    in_mix: list[int] = Field(default_factory=list, max_length=500)
    songs: list[int] | None = Field(default=None, max_length=idea_songs.MOST_NAMED)
    mix_name: str = Field(default="", max_length=120)
    q: str = Field(default="", max_length=200)
    limit: int = Field(default=12, ge=1, le=100)


_STATUS = {"unknown_idea": 404, "no_such_option": 404, "unknown_move": 422}


def _recent(body: PairRequest) -> list[str] | None:
    """The request's earlier moves, the technique ledger's window of them (C3)."""
    from selecta.planner_core.techniques import RECENT_WINDOW

    return list(body.recent_moves)[-RECENT_WINDOW:] if body.recent_moves else None


def _in_mix(body: PairRequest):
    """The mix so far the request names, for `planner_core.finish.in_mix`: each earlier
    transition as `techniques.played` keeps it, else the move names of `recent_moves`."""
    from selecta.planner_core import techniques
    from selecta.planner_core.finish import in_mix

    if body.played:
        recent = [techniques.played(one.move, {techniques.META_KEY: one.techniques}, one.at)
                  for one in body.played][-techniques.RECENT_WINDOW:]
    else:
        recent = _recent(body) or []
    return in_mix(recent, body.at)


def _refused(error: planning.PlanningRefused) -> HTTPException:
    # anything else (plan_changed, too_few_measured, cannot_plan) is about the songs' state
    return HTTPException(status_code=_STATUS.get(error.code, 409), detail=error.detail())


def install(
    app: FastAPI,
    *,
    engine: Engine,
    current_claims: Callable[..., Claims],
    principal_for: Callable[..., Any],
    artifacts: Callable[[], ArtifactStore],
) -> None:
    """Mount the planning routes. Every one needs `library.read` in the caller's workspace."""

    def store_for(request: Request, claims: Claims) -> EngineStore:
        principal = principal_for(engine, claims, request.headers.get("x-workspace-id"))
        if not principal.can(WorkspaceAction.LIBRARY_READ):
            raise HTTPException(status_code=403, detail={"code": "not_allowed"})
        return EngineStore(engine, principal.workspace.id)

    def songs_of(store: EngineStore, ids: list[int], *, playable: bool) -> tuple[list, list]:
        """The measured songs among `ids`, and the ids that aren't measured. With `playable`,
        songs the member keeps out of built mixes (Never play) are left out, as on Desktop."""
        from selecta.engine_store.songs import load_songs

        found, missing = load_songs(store, artifacts(), ids)
        if playable and found:
            # Desktop's planner reads only songs that are music (`db.load_library`); a song the
            # member set aside here is left out the same way (T-20261126-3f92)
            ids_found = [song.id for song in found]
            out = _never(store, ids_found) | facts_store.set_aside(store, ids_found)
            found = [song for song in found if song.id not in out]
        return found, missing

    def pair(store: EngineStore, body: PairRequest):
        found, missing = songs_of(store, [body.a, body.b], playable=False)
        if missing:
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "not_measured",
                    "message": "SelectaDJ hasn't measured these songs yet.",
                    "not_measured": missing,
                },
            )
        by_id = {song.id: song for song in found}
        return by_id[body.a], by_id[body.b]

    @app.post("/api/planning/candidates")
    def plan_candidates(
        body: CandidatesRequest,
        request: Request,
        claims: Claims = Depends(current_claims),  # noqa: B008
    ) -> dict[str, Any]:
        """Every ranked way from A into B, the first few with their scripts, and the cut."""
        store = store_for(request, claims)
        a, b = pair(store, body)
        try:
            with _in_mix(body):
                return planning.candidates(
                    a,
                    b,
                    body.move,
                    body.leave_after,
                    body.scripts,
                    body.language,
                    memory=_memory(store),
                    used_moves=body.used_moves,
                    recent_moves=_recent(body),
                    avoid_moves=body.avoid_moves,
                    preferred_moves=body.preferred_moves,
                )
        except planning.PlanningRefused as error:
            raise _refused(error) from None

    @app.post("/api/planning/candidates/script")
    def plan_script(
        body: ScriptRequest,
        request: Request,
        claims: Claims = Depends(current_claims),  # noqa: B008
    ) -> dict[str, Any]:
        """One more option's script, by its place in the list a candidates answer sent."""
        store = store_for(request, claims)
        a, b = pair(store, body)
        try:
            with _in_mix(body):
                return planning.one_script(
                    a,
                    b,
                    body.option,
                    body.fingerprint,
                    body.move,
                    body.leave_after,
                    body.language,
                    memory=_memory(store),
                    used_moves=body.used_moves,
                    recent_moves=_recent(body),
                    avoid_moves=body.avoid_moves,
                    preferred_moves=body.preferred_moves,
                )
        except planning.PlanningRefused as error:
            raise _refused(error) from None

    @app.post("/api/planning/next-step")
    def plan_next_step(
        body: NextStepRequest,
        request: Request,
        claims: Claims = Depends(current_claims),  # noqa: B008
    ) -> dict[str, Any]:
        """The repair rule's next step for these options and attempts. Reads nothing stored."""
        from selecta.planner_core.repair import Attempted, Option, next_step

        store_for(request, claims)
        try:
            options = [Option.from_json(option.model_dump()) for option in body.options]
            attempts = [Attempted.from_json(attempt.model_dump()) for attempt in body.attempts]
        except (TypeError, ValueError, KeyError):
            raise HTTPException(status_code=422, detail={"code": "invalid_step"}) from None
        return next_step(options, attempts, body.max_repairs).to_json()

    @app.post("/api/planning/take-step")
    def plan_take_step(
        body: TakeStepRequest,
        request: Request,
        claims: Claims = Depends(current_claims),  # noqa: B008
    ) -> dict[str, Any]:
        """For one take: tighten the beats, or which of two takes to keep."""
        from selecta.planner_core.repair import AuditFacts, take_step

        store_for(request, claims)
        try:
            first = AuditFacts.from_json(body.first.model_dump())
            second = None if body.second is None else AuditFacts.from_json(body.second.model_dump())
        except (TypeError, ValueError, KeyError):
            raise HTTPException(status_code=422, detail={"code": "invalid_step"}) from None
        return take_step(first, second).to_json()

    @app.post("/api/planning/order")
    def plan_order(
        body: OrderRequest,
        request: Request,
        claims: Claims = Depends(current_claims),  # noqa: B008
    ) -> dict[str, Any]:
        """The order of a mix from these songs and the move into each, as the Desktop builds
        an idea. Songs not measured yet are named, never dropped silently. One plan at a time
        for each account, and none outlives its browser's wait (`plan_runs`)."""
        store = store_for(request, claims)
        with plan_runs.one_at_a_time(store.workspace_id):
            return _order(store, body)

    def _order(store: EngineStore, body: OrderRequest) -> dict[str, Any]:
        named = (
            list(dict.fromkeys(body.songs))
            if body.songs is not None
            else _all_workspace_song_ids(store)
        )
        # one read of the member's taste serves the shortlist and the planner's memory
        taste = _taste(store)
        many = None
        if len(named) > planning.MAX_ORDER_SONGS:
            many = _best_suited(
                store, named, body.idea, (body.start, body.end), loved=body.loved, taste=taste
            )
        pool_ids = many[0] if many else named
        plan_stop.check()  # a newer plan replaced this one while the library was read
        found, missing = songs_of(store, pool_ids, playable=True)
        # Keep explicitly pinned opener/ending even if marked never_play on the account.
        found_ids = {song.id for song in found}
        missing_pinned = [
            song for song in (body.start, body.end) if song is not None and song not in found_ids
        ]
        if missing_pinned:
            extra_found, _extra_missing = songs_of(store, missing_pinned, playable=False)
            found.extend(extra_found)
            found_ids.update(song.id for song in extra_found)
        if many:
            # songs the idea passed over are neither missing nor kept out
            _chosen, measured, left = many
            missing = [song for song in named if song not in measured]
        else:
            left = set(named) - set(missing) - found_ids
        aside = facts_store.set_aside(store, sorted(left))
        left_out = sorted(left - aside)
        for name in ("start", "end"):
            chosen = getattr(body, name)
            if chosen is not None and chosen not in found_ids:
                raise HTTPException(
                    status_code=409,
                    detail={
                        "code": f"{name}_not_available",
                        "message": f"The {name} song isn't measured, or is kept out of mixes.",
                    },
                )
        years = _release_years(store, [song.id for song in found])
        phrases = _word_phrases(store, [song.id for song in found])
        plan_stop.check()
        try:
            answer = planning.order(
                found,
                body.idea,
                body.count,
                body.start,
                body.end,
                body.language,
                body.stems,
                None if body.energy_arc is None else [p / 100 for p in body.energy_arc],
                body.seed,
                memory=_memory(store, taste),
                years=years,
                phrases=phrases,
                first=body.first and flags.on("mixes.first_peak"),
            )
        except planning.PlanningRefused as error:
            error.extra.update(not_measured=missing, never_play=left_out, set_aside=sorted(aside))
            raise _refused(error) from None
        return {
            **answer, "not_measured": missing, "never_play": left_out, "set_aside": sorted(aside)
        }

    @app.post("/api/planning/ideas")
    def plan_ideas(
        body: IdeasRequest,
        request: Request,
        claims: Claims = Depends(current_claims),  # noqa: B008
    ) -> dict[str, Any]:
        """The mix ideas these songs support, as Desktop's idea cards: over every song named,
        from their numbers alone (idea_songs.py), so a big library costs one read."""
        store = store_for(request, claims)
        named = (
            list(dict.fromkeys(body.songs))
            if body.songs is not None
            else _all_workspace_song_ids(store)
        )
        found = idea_songs.summaries(store, named)
        measured = [song.id for song in found]
        out = _never(store, measured) | facts_store.set_aside(store, measured)
        found = [song for song in found if song.id not in out]
        missing = [song for song in named if song not in set(measured)]
        years = _release_years(store, [song.id for song in found])
        return {"ideas": planning.ideas(found, body.language, years=years), "not_measured": missing}

    @app.post("/api/planning/suggest")
    def plan_suggest(
        body: SuggestRequest,
        request: Request,
        claims: Claims = Depends(current_claims),  # noqa: B008
    ) -> dict[str, Any]:
        """Rank candidate songs for a slot in a mix (`before -> X -> after`) using the exact
        same musical scorer as Desktop `/api/mix/suggest`."""
        from collections import Counter

        from selecta.planner_core.beam import _artist, rank_candidates
        from selecta.planner_core.vibes import belonging, traits_of

        store = store_for(request, claims)
        named = (
            list(dict.fromkeys(body.songs))
            if body.songs is not None
            else _all_workspace_song_ids(store)
        )
        # Ensure before/after/in_mix neighbours are loaded even if not in `songs`.
        needed = [s for s in (body.before, body.after, *body.in_mix) if s is not None]
        all_ids = list(dict.fromkeys([*needed, *named]))
        if not all_ids:
            return {"songs": []}
        # For very large libraries, pre-filter musically by anchor affinity so latency stays low.
        pool_ids = all_ids
        if len(all_ids) > planning.MAX_ORDER_SONGS:
            summaries = idea_songs.summaries(store, all_ids)
            by_sum = {song.id: song for song in summaries}
            anchors = [
                by_sum[s] for s in (body.before, body.after) if s is not None and s in by_sum
            ]
            text = body.q.strip().casefold()
            candidates = [
                song
                for song in summaries
                if not text or text in f"{song.artist} {song.title}".casefold()
            ]
            candidates.sort(key=lambda song: (-_anchor_affinity(song, anchors), song.id))
            pinned = list(dict.fromkeys(needed))
            best = [song.id for song in candidates if song.id not in set(pinned)]
            pool_ids = [*pinned, *best[: max(planning.MAX_ORDER_SONGS - len(pinned), 0)]]

        found, _missing = songs_of(store, pool_ids, playable=True)
        found_ids = {song.id for song in found}
        missing_anchors = [
            s for s in (body.before, body.after) if s is not None and s not in found_ids
        ]
        if missing_anchors:
            extra, _ = songs_of(store, missing_anchors, playable=False)
            found.extend(extra)
        by_id = {song.id: song for song in found}
        before_song = by_id.get(body.before) if body.before is not None else None
        after_song = by_id.get(body.after) if body.after is not None else None
        used = set(body.in_mix)
        if body.before is not None:
            used.add(body.before)
        if body.after is not None:
            used.add(body.after)
        phrases = _word_phrases(store, [song.id for song in found]) if before_song else {}
        years = _release_years(store, [song.id for song in found])
        traits = traits_of(found, years)
        around = [by_id[s] for s in body.in_mix if s in by_id]
        nearby_artists = {_artist(s) for s in (before_song, after_song) if s is not None}
        ranked = rank_candidates(
            before_song,
            after_song,
            found,
            used,
            phrases,
            around=around,
            belongs=belonging(body.mix_name, found, traits) if body.mix_name else None,
            nearby_artists=nearby_artists,
            memory=_memory(store),
        )
        text = body.q.strip().casefold()
        if text:
            ranked = [
                item
                for item in ranked
                if text in f"{item.song.artist} {item.song.title}".casefold()
            ]
        else:
            seen: Counter[str] = Counter()
            varied = []
            for item in ranked:
                artist = _artist(item.song)
                seen[artist] += 1
                if seen[artist] <= 2:
                    varied.append(item)
            ranked = varied
        return {
            "songs": [
                {
                    "song_id": item.song.id,
                    "artist": item.song.artist,
                    "title": item.song.title,
                    "bpm": item.song.bpm,
                    "key": item.song.camelot,
                    "duration": item.song.duration,
                    "reason": item.reason,
                    "analysed": True,
                }
                for item in ranked[: min(body.limit, 100)]
            ]
        }


def _all_workspace_song_ids(store: EngineStore) -> list[int]:
    from selecta.engine_store.schema import analysis
    from selecta.local_media.schema import local_songs

    with store.read() as connection:
        rows = connection.execute(
            sa.select(local_songs.c.id)
            .select_from(
                local_songs.join(
                    analysis,
                    sa.and_(
                        analysis.c.song_id == local_songs.c.id,
                        analysis.c.workspace_id == local_songs.c.workspace_id,
                    ),
                )
            )
            .where(store.mine(local_songs), local_songs.c.deleted_at.is_(None))
            .order_by(local_songs.c.id)
        ).scalars()
        return [int(song_id) for song_id in rows]


def _release_years(store: EngineStore, song_ids: list[int]) -> dict[int, int]:
    from selecta.local_media.schema import local_songs

    if not song_ids or store.library:
        return {}
    found: dict[int, int] = {}
    with store.read() as connection:
        for start in range(0, len(song_ids), idea_songs.CHUNK):
            part = song_ids[start : start + idea_songs.CHUNK]
            for song_id, year in connection.execute(
                sa.select(local_songs.c.id, local_songs.c.release_year).where(
                    store.mine(local_songs),
                    local_songs.c.id.in_(part),
                    local_songs.c.release_year.is_not(None),
                )
            ):
                found[int(song_id)] = int(year)
    return found


def _word_phrases(store: EngineStore, song_ids: list[int]) -> dict[tuple[int, int], str]:
    if len(song_ids) < 2 or store.library or not store.workspace_id:
        return {}
    from selecta.local_media.links import workspace_links

    wanted = set(song_ids)
    phrases: dict[tuple[int, int], str] = {}
    try:
        with store.read() as connection:
            links, _songs = workspace_links(connection, store.workspace_id)
    except sa.exc.SQLAlchemyError:
        return {}
    for link in links:
        a_id, b_id = int(link.song_a), int(link.song_b)
        if a_id in wanted and b_id in wanted and link.phrase:
            phrases.setdefault((a_id, b_id), str(link.phrase))
    return phrases


def _anchor_affinity(candidate, anchors: list) -> float:
    """Musical compatibility between a candidate track and pinned opener/ending anchor(s)."""
    from selecta.analysis.key import camelot_distance
    from selecta.analysis.song import genre_family

    if not anchors:
        return 0.0
    best = 0.0
    for anchor in anchors:
        score = 0.0
        # Tempo closeness (including half/double-time match).
        if anchor.bpm and candidate.bpm:
            ratios = (
                abs(candidate.bpm - anchor.bpm) / max(anchor.bpm, 1.0),
                abs(candidate.bpm * 2.0 - anchor.bpm) / max(anchor.bpm, 1.0),
                abs(candidate.bpm - anchor.bpm * 2.0) / max(anchor.bpm * 2.0, 1.0),
            )
            best_ratio = min(ratios)
            score += max(0.0, 1.0 - best_ratio / 0.14) * 2.2
        # Harmonic closeness (Camelot wheel distance 0..6).
        if anchor.camelot and candidate.camelot:
            try:
                dist = camelot_distance(anchor.camelot, candidate.camelot)
            except (ValueError, IndexError, TypeError):  # a Camelot code that can't be read
                dist = 6
            score += max(0.0, 1.0 - dist / 4.0) * 1.8
        # Energy proximity.
        if anchor.energy is not None and candidate.energy is not None:
            score += max(0.0, 1.0 - abs(candidate.energy - anchor.energy) / 0.5) * 1.0
        # Genre family cohesion when genres are known.
        a_fam = genre_family(getattr(anchor, "genre", None))
        c_fam = genre_family(getattr(candidate, "genre", None))
        if a_fam != "other" and a_fam == c_fam:
            score += 0.8
        if score > best:
            best = score
    return best


def _best_suited(
    store: EngineStore,
    named: list[int],
    idea: str,
    keep: tuple[int | None, ...],
    *,
    loved: dict[int, int] | None = None,
    taste: TasteSnapshot | None = None,
) -> tuple[list[int], set[int], set[int]]:
    """Of a big library, the `MAX_ORDER_SONGS` songs that suit the idea and pinned anchors best
    (musically, never by title), plus the pinned opener/ending songs. `taste`: the member's
    snapshot when the caller already read it (read here otherwise)."""
    from selecta.planner_core.vibes import eligible, resolve_vibe, traits_of

    vibe = resolve_vibe(idea)
    if vibe is None:
        refusal = planning.PlanningRefused("unknown_idea", "There's no mix idea by that name.")
        raise _refused(refusal)
    found = idea_songs.summaries(store, named)
    by_id = {song.id: song for song in found}
    ids = list(by_id)
    out = _never(store, ids) | facts_store.set_aside(store, ids)
    pinned_ids = [song for song in keep if song is not None and song in by_id]
    anchors = [by_id[song] for song in pinned_ids]
    pool = [song for song in found if song.id not in out]
    years = _release_years(store, [song.id for song in found])
    traits = traits_of(found, years)
    loved_map = loved or {}
    if taste is None:
        taste = _taste(store)
    harmonic_protected = taste.protected_harmonic_ids()

    def rank_key(song):
        belongs = float(vibe.belongs(song, traits[song.id]))
        affinity = _anchor_affinity(song, anchors)
        room_soft = min(max(int(loved_map.get(song.id, 0)), 0), 5) * 0.02
        taste_prior = taste.song_prior(song.id)
        harmonic_lift = 0.25 if song.id in harmonic_protected else 0.0
        return (-(affinity + belongs + room_soft + taste_prior + harmonic_lift), song.id)

    ranked = sorted(eligible(vibe, pool, traits), key=rank_key)
    # Protect pinned anchors AND approved harmonic pairs before MAX_ORDER_SONGS truncation
    wanted = list(dict.fromkeys(pinned_ids))
    eligible_ids = {song.id for song in ranked}
    for a_id, b_id in taste.harmonic_yes:
        if len(wanted) >= planning.MAX_ORDER_SONGS - 2:
            break
        if a_id in eligible_ids and b_id in eligible_ids:
            if a_id not in wanted:
                wanted.append(a_id)
            if b_id not in wanted:
                wanted.append(b_id)
    wanted_set = set(wanted)
    best = [song.id for song in ranked if song.id not in wanted_set]
    return [*wanted, *best[: max(0, planning.MAX_ORDER_SONGS - len(wanted))]], set(ids), out


def _crowd_blend_marks(store: EngineStore) -> list[tuple[int, int, int]]:
    """Personal room-loved blends (`zone_key == ""`, `next_song_id > 0, rooms > 0`) from rooms
    where `learn_from_guests` was enabled. Strictly excludes Business venue-zone marks."""
    if not store.workspace_id:
        return []
    from selecta.rooms.social_schema import crowd_marks

    try:
        with store.read() as connection:
            rows = connection.execute(
                sa.select(
                    crowd_marks.c.song_id,
                    crowd_marks.c.next_song_id,
                    crowd_marks.c.rooms,
                ).where(
                    crowd_marks.c.workspace_id == store.workspace_id,
                    crowd_marks.c.zone_key == "",
                    crowd_marks.c.next_song_id > 0,
                    crowd_marks.c.rooms > 0,
                )
            ).all()
    except sa.exc.SQLAlchemyError:
        return []
    return [(int(row.song_id), int(row.next_song_id), int(row.rooms)) for row in rows]


def _taste(store: EngineStore) -> TasteSnapshot:
    """The member's taste snapshot (`taste.graph.load_taste`), read once per request."""
    from selecta.taste.graph import load_taste

    return load_taste(store.engine, store.workspace_id)


def _memory(store: EngineStore, taste: TasteSnapshot | None = None):
    """What this workspace's seams, verdicts, Unified Taste Graph (favourites, listening affinity,
    opt-in room guest reactions) and Harmonic matches teach the planner (`SeamMemory`). `taste`:
    the snapshot the caller already read, so one request reads it once."""
    from selecta.cloud_brain import chord_answers
    from selecta.engine_store import seams
    from selecta.planner_core.memory import SeamMemory
    from selecta.taste.graph import teach_memory

    mem = SeamMemory.from_states(seams.records(store))
    # the snapshot's crowd blends are the same personal, opted-in marks `_crowd_blend_marks` reads
    teach_memory(mem, _taste(store) if taste is None else taste)
    return chord_answers.taught(mem, store)


def _never(store: EngineStore, ids: list[int]) -> set[int]:
    from selecta.local_media.schema import local_songs

    with store.read() as connection:
        rows = connection.execute(
            sa.select(local_songs.c.id).where(
                store.mine(local_songs),
                local_songs.c.id.in_(ids),
                local_songs.c.never_play.is_(True),
            )
        ).scalars()
        return {int(song_id) for song_id in rows}


__all__ = ["install"]
