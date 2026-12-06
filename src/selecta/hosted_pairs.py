"""One hand-off between two songs of the cloud library, rendered by the cloud studio
(`cloud.studio_seams`, two-places plan Phase 5).

`pair_state` is the seam half of `hosted_render.mix_state` for one pair named by catalogue song
ids. Each song is found by its cloud copy (`local_media.store.cloud_copies`: the oldest live
upload of any of the song's hashes), then the pair gets what a server mix asks for:

- each song's analysis (`hosted_render.prepare_songs`) and lossless playback file
  (`work.proxies.prepare`, the `play.proxy` the player uses): `prepared`;
- the seam's job, made by `_seam_spec` and found by `seam_hash`, its first job paid from the
  day's transition allowance (`hosted_caps`): `look` and `make`;
- the rendered seam kept in the engine store (`keep_in_store`).

`mix_state` runs the same steps over every pair of its order, so its jobs and hashes are the
ones it always made (`tests/test_hosted_pairs.py` holds it to a recorded run).

When the seam is ready the answer carries what the shared player needs to play it as a rendered
clip (web/src/dsp/seams.ts `RenderedClip`): the clip's signed link and cue points, the level each
song was rendered at, and each song's signed lossless file with its SHA-256. While it is queued
or running the answer already carries the levels it will be made at, so the player can start a
song at that level before its next transition is ready.
"""

from __future__ import annotations

import logging
import math
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

import sqlalchemy as sa
from sqlalchemy.engine import Connection, Engine

from selecta import hosted_brain, hosted_caps, hosted_refresh, hosted_render, hosted_status
from selecta.config import SAMPLE_RATE
from selecta.hosted_context import ask, pair_context
from selecta.persistence import transaction
from selecta.planner_core import techniques
from selecta.scheduling.policy import Lane
from selecta.storage.keys import original_key

log = logging.getLogger(__name__)

FLAG = "cloud.studio_seams"
LANES = (Lane.INTERACTIVE, Lane.STANDARD)
NO_TIMING = "This transition's timing is missing, so it plays live."
NO_LEVEL = "The level this transition was made at is unknown, so it plays live."


class NoCloudCopy(LookupError):
    """A song of the pair has no live upload in this workspace's cloud library, or is not a song
    of this workspace: the two read alike."""

    def __init__(self, sides: Sequence[str]) -> None:
        super().__init__(", ".join(sides))
        self.sides = list(sides)


def assets_of(engine: Engine, workspace_id: str, song_ids: Sequence[int]) -> dict[int, str]:
    """Each live catalogue song's cloud copy (its oldest upload), by song id."""
    from selecta.local_media.schema import local_songs
    from selecta.local_media.store import cloud_copies

    wanted = [int(song_id) for song_id in song_ids]
    with transaction(engine, workspace_id) as conn:
        live = set(conn.execute(sa.select(local_songs.c.id).where(
            local_songs.c.workspace_id == workspace_id, local_songs.c.id.in_(wanted),
            local_songs.c.deleted_at.is_(None))).scalars())
        copies = cloud_copies(conn, workspace_id, [song_id for song_id in wanted
                                                   if song_id in live])
    return {song_id: str(found["asset_id"]) for song_id, found in copies.items()}


def prepared(engine: Engine, work, workspace_id: str, ids: Sequence[str], *,
             retry: bool = False, created_by: str | None = None):
    """What any hand-off of these uploads needs first: their analysis jobs, each side's facts
    for a planner-core seam, and their lossless playback files. Returns (facts or None,
    playback by asset id)."""
    from selecta.work import proxies

    hosted_render.prepare_songs(engine, work, workspace_id, ids, retry=retry,
                                created_by=created_by)
    with transaction(engine, workspace_id) as conn:
        # only this workspace's own live songs: anyone else's id reads as a missing song
        mine = hosted_render._songs(conn, workspace_id, ids)
    own = [song["id"] for song in mine]
    # cloud.hosted_brain: each seam is the planner core's, built from the engine store's facts
    brain = (hosted_brain.side_facts(engine, workspace_id, [s["sha256"] for s in mine])
             if hosted_brain.on() and mine else None)
    playback = {p.asset_id: p for p in proxies.prepare(
        work.store, workspace_id, own, need="mix", created_by=created_by)} if own else {}
    return brain, playback


def read_songs(conn: Connection, workspace_id: str, ids: Sequence[str], playback: dict,
               read_object: Callable[[str, Path], Path] | None):
    """The songs in order, each with its analysis key, loudness, genre and playback file's SHA-256,
    and (hash, analysis key, audio id) of each analysed one, for `keep_in_store`."""
    from selecta.local_media.schema import local_songs

    render = hosted_render
    by_id = {song["id"]: song for song in render._songs(conn, workspace_id, ids)}
    songs = [by_id[i] for i in ids if i in by_id]
    shas = list({song["sha256"].lower() for song in songs if song.get("sha256")})
    genre_by_sha: dict[str, str] = {}
    if shas:
        for row in conn.execute(
            sa.select(local_songs.c.content_sha256, local_songs.c.genre).where(
                local_songs.c.workspace_id == workspace_id,
                local_songs.c.content_sha256.in_(shas),
                local_songs.c.deleted_at.is_(None),
                local_songs.c.genre.is_not(None),
            )
        ):
            if isinstance(row.genre, str) and row.genre.strip():
                genre_by_sha.setdefault(str(row.content_sha256).lower(), row.genre.strip())
    digests = [render.analysis_hash(song["sha256"]) for song in songs]
    art_by = render._artifacts_map(conn, workspace_id, "analysis", digests)
    job_by = render._latest_jobs_map(conn, workspace_id, render.ANALYSE, digests)
    pb_hashes = [
        playback[s["id"]].input_hash
        for s in songs
        if s["id"] in playback and playback[s["id"]].status == "ready"
    ]
    pb_by = render._artifacts_map(conn, workspace_id, "playback", pb_hashes)
    analysed: list[tuple[str, str, str | None]] = []
    for song, digest in zip(songs, digests, strict=True):
        genre = genre_by_sha.get(song["sha256"].lower())
        if genre:
            song["genre"] = genre
        row = art_by.get(digest)
        song["analysis_key"] = render._first_key(row["keys"]) if row is not None else None
        # which bar features the analysis holds (2: the tone bars), for a tone-matched seam's key
        song["features"] = hosted_refresh.made_with(row)[1] if row is not None else None
        job = job_by.get(digest)
        # during a refresh (`hosted_refresh`), what the analysis it refreshes answered
        result = hosted_refresh.result_of(job)
        song["loudness"] = render._loudness(result, song["analysis_key"], read_object)
        made = playback.get(song["id"])
        if made is not None and made.status == "ready":
            found = pb_by.get(made.input_hash)
            song["file_sha256"] = found["checksum"] if found is not None else None
        elif made is not None and made.status == "direct":
            song["file_sha256"] = song["sha256"]
        if song["analysis_key"]:
            analysed.append((song["sha256"], song["analysis_key"], result.get("audio_id")))
    return songs, analysed


def _reusable_seam(
    conn: Connection,
    workspace_id: str,
    a_sha: str,
    b_sha: str,
    mix_context: dict[str, Any] | None,
    core: Mapping[str, str] | None = None,
) -> tuple[Any, str, str | None] | None:
    """Reuse an already-rendered, audit-passed Cloud seam for (a, b) whose move is fresh for this
    mix context (not rated bad, not avoided, not repeating the immediately preceding move, using
    no technique the mix's ledger refuses (`planner_core.techniques`), and respecting
    `leave_after`) so identical song pairs never burn worker CPU twice. A failed read is logged
    and the seam is rendered (C4: a wrong import here once hid every reuse).

    Only a seam that sounds as one asked for now would is reused: made by this render version,
    with the craft flags and tone facts this seam's key names (`core`, `hosted_render._core_part`),
    so a flag change or a song's new tone facts are never served from an older seam (C7)."""
    if not mix_context:
        return None
    from selecta.engine_store import seams as stored
    from selecta.engine_store.schema import seam_attestations as made
    from selecta.engine_store.schema import seams as seams_table
    from selecta.local_media.schema import local_songs
    from selecta.work.schema import artifacts

    try:
        song_rows = conn.execute(
            sa.select(local_songs.c.id, local_songs.c.content_sha256).where(
                local_songs.c.workspace_id == workspace_id,
                local_songs.c.deleted_at.is_(None),
                local_songs.c.content_sha256.in_([a_sha.lower(), b_sha.lower()]),
            )
        ).all()
        by_sha = {str(r.content_sha256).lower(): int(r.id) for r in song_rows if r.content_sha256}
        song_a, song_b = by_sha.get(a_sha.lower()), by_sha.get(b_sha.lower())
        if song_a is None or song_b is None:
            return None
        rows = conn.execute(
            sa.select(
                seams_table.c.key,
                seams_table.c.style,
                seams_table.c.rating,
                seams_table.c.passed,
                seams_table.c.fell_back,
            )
            .join(
                made,
                sa.and_(
                    made.c.workspace_id == seams_table.c.workspace_id,
                    made.c.key == seams_table.c.key,
                    made.c.studio == stored.WORKER,
                ),
            )
            .where(
                seams_table.c.workspace_id == workspace_id,
                seams_table.c.song_a == song_a,
                seams_table.c.song_b == song_b,
            )
        ).mappings().all()
        if not rows:
            return None
        recent = mix_context.get("recent_moves") or []
        last_move = recent[-1] if isinstance(recent, list) and recent else None
        used = mix_context.get("used_moves")
        used = used if isinstance(used, dict) else {}
        avoid = set(mix_context.get("avoid_moves") or ())
        leave_after = mix_context.get("leave_after")
        eligible = [
            r for r in rows
            if r["passed"] is not False
            and r["fell_back"] is not True
            and r["rating"] != "bad"
            and r["style"] not in avoid
            and (last_move is None or r["style"] != last_move)
            and isinstance(r["key"], str) and r["key"].startswith("w")
        ]
        if not eligible:
            return None
        eligible.sort(
            key=lambda r: (
                0 if r["rating"] == "good" else 1,
                1 if r["style"] == "cut_on_one" else 0,
                int(used.get(r["style"], 0)),
            )
        )
        ledger, now = techniques.from_context(mix_context)
        for cand in eligible:
            prefix = cand["key"][1:]
            art_row = conn.execute(
                sa.select(artifacts).where(
                    artifacts.c.workspace_id == workspace_id,
                    artifacts.c.kind == "seam",
                    artifacts.c.input_hash.like(f"{prefix}%"),
                )
            ).mappings().first()
            if art_row is None or not _sounds_as_now(conn, workspace_id, art_row, core):
                continue
            settings = (art_row["provenance"] or {}).get("settings") or {}
            made_with = _techniques(settings.get("techniques")) or [str(cand["style"])]
            if not techniques.allowed(made_with, ledger, now=now):
                # the ledger a fresh render's planner hears (`move_fit._variety_delta`): a trick
                # the crowd notices keeps its distance, reused or not
                continue
            if isinstance(leave_after, int | float):
                cues = hosted_render._cues(art_row)
                if cues is None or cues[0] <= float(leave_after):
                    continue
            return art_row, str(art_row["input_hash"]), cand["style"]
    except sa.exc.SQLAlchemyError:
        # reuse never blocks rendering, but a broken read is said, never hidden (C4)
        log.warning("hosted seam reuse could not read the stored seams", exc_info=True)
        return None
    return None


def _sounds_as_now(conn: Connection, workspace_id: str, art_row, core) -> bool:
    """Whether a stored seam was made as one asked for now would be (`_reusable_seam`)."""
    versions = (art_row["provenance"] or {}).get("versions") or {}
    if versions.get("render") != hosted_render.RENDER_VERSION:
        return False
    job = hosted_render._latest_job(conn, workspace_id, hosted_render.SEAM,
                                    f"hosted-seam:{art_row['input_hash']}")
    made = (job["input_ref"] if job is not None else None) or {}
    want = core or {}
    return all(str(made.get(name) or "") == str(want.get(name) or "")
               for name in ("craft", "tone"))


def look(conn: Connection, workspace_id: str, index: int, a: dict, b: dict, move: str | None,
         brain: dict | None, retry: bool, mix_context: dict[str, Any] | None = None):
    """Where one hand-off stands: (its entry, what to make or None, the rendered seam for
    `keep_in_store` or None)."""
    render = hosted_render
    asked = mix_context
    if brain is not None:
        # cloud.hosted_stems: a planner-core seam may split the stretches it needs, and its hash
        # says so (hosted_stems.with_stems); the job below carries the same context
        from selecta.hosted_stems import with_stems

        mix_context = with_stems(mix_context)
    core, pair = render._core_part(brain, a, b, mix_context)
    digest = render.seam_hash(a["sha256"], b["sha256"], move, core)
    row = render._artifact(conn, workspace_id, "seam", digest)
    reused_move: str | None = None
    if row is None and move is None and not retry and asked:
        reused = _reusable_seam(conn, workspace_id, a["sha256"], b["sha256"], asked, core)
        if reused is not None:
            row, digest, reused_move = reused
    rendered = None if row is None else {
        "a_sha256": a["sha256"], "b_sha256": b["sha256"], "digest": digest, "row": row}
    job = render._latest_job(conn, workspace_id, render.SEAM, f"hosted-seam:{digest}")
    result = (job["result"] if job is not None else None) or {}
    prov_settings = ((row["provenance"] or {}).get("settings") or {}) if row is not None else {}
    cached_move = result.get("move") or prov_settings.get("move") or reused_move
    cached_fell_back = result.get("fell_back")
    if cached_fell_back is None:
        cached_fell_back = prov_settings.get("fell_back")
    cached_passed = result.get("audit_passed")
    if cached_passed is None:
        cached_passed = prov_settings.get("passed")
    cached_rev = int(result.get("engine_rev") or prov_settings.get("engine_rev") or 0)
    from selecta import flags

    stale_legacy_cut = (
        row is not None
        and move is None
        and flags.on("planner.smart_routing")
        and cached_move == "cut_on_one"
        and (cached_fell_back is True or cached_passed is False)
        and cached_rev < 2
    )
    state = render._state(row, job)
    # a failed transition is tried again only on Try again (it plays as a plain change
    # meanwhile); a job that can never publish, or was cancelled, is replaced at once.
    # Legacy pre-upgrade auto `cut_on_one` fallbacks/warnings self-heal once (`engine_rev < 2`).
    why = hosted_status.needs_new(
        row is not None and not stale_legacy_cut,
        job,
        render._output("seam", digest),
        retry=retry or stale_legacy_cut,
    )
    wanted = None
    if row is None and not (a["analysis_key"] and b["analysis_key"]):
        state = {"state": "waiting_for_analysis"}
    elif why is not None:
        wanted = (index, a, b, move, job, pair, mix_context)
        state = {"state": "queued"}
    from selecta.engine_store.hosted_seams import worker_seam_key

    seam = {"index": index, "planned_move": move, **state, "row": row,
            "seam_key": worker_seam_key(digest),
            "move": result.get("move") or reused_move, "passed": result.get("audit_passed"),
            "fell_back": result.get("fell_back"), "checks": result.get("checks")}
    moved = _key_move(((row["provenance"] or {}).get("settings") or {}).get("key_move")
                      if row is not None else None)
    if moved is not None:
        # cloud.key_moved_blend: the track list says what the made seam did (hostedWords.ts)
        seam["key_move"] = moved
    return seam, wanted, rendered


def make(engine: Engine, work, workspace_id: str, wanted: tuple, lane, created_by: str | None,
         durations) -> tuple[str | None, bool]:
    """`look`'s job for a hand-off. A first job takes this account's measured seconds for the
    move from today's transition allowance (`hosted_caps`); a renewal or Try again takes
    nothing. Returns (why it wasn't made, whether the allowance was the reason)."""
    _index, a, b, move, old, pair, *rest = wanted
    mix_context = rest[0] if rest else None
    return hosted_render._make_paid(
        engine, work,
        hosted_render._seam_spec(workspace_id, a, b, move, lane, created_by, pair, mix_context),
        old, hosted_caps.TRANSITIONS, durations.expected(hosted_render.SEAM, move))


def keep_in_store(engine, workspace_id, analysed, rendered, read_object, client, buckets):
    """The engine store's copy of what the workers made (`cloud.brain`): each analysed song's
    facts the first time (`hosted_facts.keep`, also the backfill for older uploads) and each
    rendered seam (`hosted_brain.keep_seams`). Never changes what the mix answers."""
    from selecta import flags, hosted_facts

    if not flags.on(hosted_facts.FLAG):
        return
    if client is not None and read_object is not None:
        from selecta.storage.artifacts import R2ArtifactStore

        hosted_facts.keep(engine, workspace_id, analysed, read_object,
                          R2ArtifactStore(client, buckets))
    hosted_brain.keep_seams(engine, workspace_id, rendered)


def file_key(workspace_id: str, song_id: str, made) -> str | None:
    """The stored lossless file a song plays from: the original when it already is one, else
    its playback file once made."""
    if made is not None and made.status == "direct":
        return original_key(workspace_id, song_id)
    if made is not None and made.status == "ready":
        return hosted_render._first_key(made.keys)
    return None


def pair_state(engine: Engine, work, workspace_id: str, a_song_id: int, b_song_id: int,
               move: str | None = None, lane: Lane = Lane.STANDARD, *, client, buckets,
               created_by: str | None = None, retry: bool = False,
               read_object: Callable[[str, Path], Path] | None = None,
               used_moves: dict[str, int] | None = None,
               recent_moves: Sequence[str] | None = None,
               shape: dict[str, Any] | str | None = None,
               leave_after: float | None = None,
               played: Sequence[Mapping[str, Any]] | None = None,
               at: float | None = None, lite: bool = False) -> dict[str, Any]:
    """Ask for the hand-off from song `a` to song `b` and say where it stands (module notes).

    `leave_after` is where the seam into song `a` hands over (its `b_source_end`), as the
    player knows it: the hand-off is asked for without it, and asked again with it only when
    that answer starts inside the seam before (`hosted_context.ask`, C1), as a mix asks.
    `played` and `at` are the mix so far, as `hosted_context.seam_context` reads them.

    Raises `NoCloudCopy` naming the sides (`a`, `b`) with no cloud copy. Answers `state`
    (`ready`, `queued`, `running`, `waiting_for_analysis`, `failed` or `refused`, with `why`
    and, when refused, `code`: `allowance_used` or `not_admitted`), `planned_move`, `move`,
    `passed`, `fell_back`, `checks`, `files` ({a, b}, each `{url, sha256, sample_rate,
    seconds}` or null while preparing), `levels` when ready, queued or running (each song's
    loudness known) and, only when ready, `clip`. With `lite` (`cloud.data_saver`) each file and
    the clip also name a compressed copy for a phone plan (`hosted_lite.add`).
    """
    from selecta import hosted_estimate

    found = assets_of(engine, workspace_id, [a_song_id, b_song_id])
    missing = [side for side, song_id in (("a", a_song_id), ("b", b_song_id))
               if song_id not in found]
    if missing:
        raise NoCloudCopy(missing)
    ids = [found[a_song_id], found[b_song_id]]
    brain, playback = prepared(engine, work, workspace_id, ids, retry=retry,
                               created_by=created_by)
    with transaction(engine, workspace_id) as conn:
        songs, analysed = read_songs(conn, workspace_id, ids, playback, read_object)
        if len(songs) < 2:  # its upload was deleted a moment ago
            have = {song["id"] for song in songs}
            raise NoCloudCopy([side for side, i in zip("ab", ids, strict=True) if i not in have])
        if move == "stem_studio" and shape is not None:
            from selecta import hosted_studio, studio
            from selecta.engine_store.hosted_seams import worker_seam_key
            from selecta.workers import engine_studio

            cleaned = studio.clean_shape(shape)
            session_id = engine_studio.session_hash(songs[0]["sha256"], songs[1]["sha256"])
            core = engine_studio.shape_part(cleaned, session_id)
            digest = hosted_render.seam_hash(
                songs[0]["sha256"], songs[1]["sha256"], engine_studio.STUDIO_STYLE, core
            )
            row = hosted_render._artifact(conn, workspace_id, "seam", digest)
            job = hosted_render._latest_job(
                conn, workspace_id, hosted_render.SEAM, f"hosted-seam:{digest}"
            )
            state_info = hosted_render._state(row, job)
            result = (job["result"] if job is not None else None) or {}
            seam = {
                "index": 0,
                "planned_move": move,
                **state_info,
                "row": row,
                "seam_key": worker_seam_key(digest),
                "move": result.get("move") or move,
                "passed": result.get("audit_passed"),
                "fell_back": result.get("fell_back"),
                "checks": result.get("checks"),
            }
            rendered = None if row is None else {
                "a_sha256": songs[0]["sha256"],
                "b_sha256": songs[1]["sha256"],
                "digest": digest,
                "row": row,
            }
            needs = hosted_status.needs_new(
                row is not None, job, hosted_render._output("seam", digest), retry=retry
            )
            studio_wanted = needs is not None and bool(
                songs[0]["analysis_key"] and songs[1]["analysis_key"]
            )
        else:
            studio_wanted = False
            # one context builder for this route and the mix (hosted_context, audit C10): two
            # songs the member said line up carry their shared bars (cloud.key_moved_blend), then
            # the member's verdicts, then the earlier moves for an automatic hand-off
            def looked(context):
                return look(conn, workspace_id, 0, songs[0], songs[1], move, brain, retry,
                            mix_context=context)

            if brain is not None:
                found_pair = pair_context(engine, workspace_id, songs[0]["sha256"],
                                          songs[1]["sha256"])
                seam, wanted, made = ask(looked, found_pair, move=move, leave_after=leave_after,
                                         used_moves=used_moves, recent_moves=recent_moves,
                                         played=played, at=at)
                rendered = made[-1] if made else None
            else:
                seam, wanted, rendered = looked(None)
        durations = hosted_estimate.Durations(conn, workspace_id, hosted_render.FIRST_GUESS_S)
    keep_in_store(engine, workspace_id, analysed, [rendered] if rendered else [], read_object,
                  client, buckets)
    paused = None
    copies = _copies(work, workspace_id, lane, created_by, client, buckets) if lite else None
    if move == "stem_studio" and shape is not None:
        if studio_wanted:
            try:
                spec, _ = hosted_studio.studio_seam_spec(
                    engine, workspace_id, songs[0], songs[1], cleaned,
                    lane=lane, created_by=created_by, client=client, buckets=buckets,
                    read_object=read_object,
                )
                hosted_render._make(work, spec, job)
                seam["state"] = "queued"
            except LookupError:
                seam.update(state="failed", why="Open the Studio to prepare stems first.")
        return _answer(workspace_id, songs, seam, playback, client, buckets, paused, copies)
    if wanted is not None:
        refused, by_allowance = make(engine, work, workspace_id, wanted, lane, created_by,
                                     durations)
        if refused:
            seam.update(state="refused", why=refused,
                        code="allowance_used" if by_allowance else "not_admitted")
        if by_allowance:
            with transaction(engine, workspace_id) as conn:
                paused = hosted_caps.used_up(conn, workspace_id, hosted_caps.TRANSITIONS,
                                             refused=True)
    return _answer(workspace_id, songs, seam, playback, client, buckets, paused, copies)


def _copies(work, workspace_id, lane, created_by, client, buckets):
    """cloud.data_saver: what names each compressed copy in an answer (`hosted_lite.add`), or None
    with the flag off, when the answer is exactly as before."""
    from selecta import hosted_lite

    if not hosted_lite.on():
        return None
    return lambda answer, songs, row: hosted_lite.add(
        answer, songs, row, work=work, workspace_id=workspace_id, lane=lane,
        created_by=created_by, client=client, buckets=buckets)


def _answer(workspace_id, songs, seam, playback, client, buckets, paused,
            copies=None) -> dict[str, Any]:
    row = seam.pop("row")
    seam.pop("index")
    answer: dict[str, Any] = {
        **seam, "clip": None, "levels": None,
        "files": {side: _file(workspace_id, song, playback, client, buckets)
                  for side, song in zip("ab", songs, strict=True)}}
    if seam["state"] == "ready":
        clip = _clip(workspace_id, row, client, buckets) if row is not None else None
        levels = _levels(row, *songs) if row is not None else None
        if row is None:
            answer["state"] = "running"  # its file isn't visible yet; asking again finds it
        elif clip is None:
            answer.update(state="failed", why=NO_TIMING)
        elif levels is None:
            answer.update(state="failed", why=NO_LEVEL)
        else:
            answer.update(clip=clip, levels=levels)
    elif seam["state"] in ("queued", "running"):
        # the level each song will be rendered at, so the player can start a song at it before
        # its transition is made (a song plays from its start, its next transition comes later)
        answer["levels"] = _song_levels(*songs)
    if paused:
        answer["allowance_used"] = paused
    if copies is not None:
        copies(answer, songs, row if answer["clip"] is not None else None)
    return answer


def _file(workspace_id, song, playback, client, buckets) -> dict[str, Any] | None:
    key = file_key(workspace_id, song["id"], playback.get(song["id"]))
    url = hosted_render._sign(client, buckets, key, workspace_id) if key else None
    if not url or not song.get("file_sha256"):
        return None
    # a playback file is made at 44.1 kHz (`proxies.PLAYBACK_RATE`), and one that plays as it is
    # already is, like the clip
    return {"url": url, "sha256": song["file_sha256"], "sample_rate": SAMPLE_RATE,
            "seconds": song["duration_s"]}


def _clip(workspace_id, row, client, buckets) -> dict[str, Any] | None:
    cues = hosted_render._cues(row)
    key = hosted_render._first_key(row["keys"])
    url = hosted_render._sign(client, buckets, key, workspace_id) if key else None
    if cues is None or not url:
        return None
    settings = (row["provenance"] or {}).get("settings") or {}
    switch_at = settings.get("switch_at")
    clip = {"url": url, "sha256": row["checksum"], "a_source_start": cues[0],
            "b_source_end": cues[1], "seconds": cues[2], "sample_rate": SAMPLE_RATE,
            # from the worker's record when it has them (older seams don't): null means the
            # player assumes a linear warp of B across the clip
            "switch_at": float(switch_at) if _finite(switch_at) else None,
            "b_warp": _warp(settings.get("b_warp"))}
    moved = _key_move(settings.get("key_move"))
    if moved is not None:
        # cloud.key_moved_blend: B moved to meet A while they overlap, said plainly; every other
        # clip's answer is exactly as before
        clip["key_move"] = moved
    used = _techniques(settings.get("techniques"))
    if used:
        # what the seam used as the worker's ledger counts it (`engine_handlers._techniques`), so
        # the player's mix so far names the same techniques the hosted mix does (C3); older seams'
        # records have none and their answers are exactly as before
        clip["techniques"] = used
    return clip


def _techniques(value: Any) -> list[str]:
    """The worker's list of techniques, plain strings only, at most 16; [] for anything else."""
    if not isinstance(value, list):
        return []
    return [name for name in value if isinstance(name, str) and name][:16]


def _key_move(value: Any) -> dict[str, Any] | None:
    """The worker's record of a key-moved blend (`engine_handlers._played`): how many semitones
    B moved, and what that did in words the player can show. None for every other seam."""
    if not isinstance(value, dict):
        return None
    semitones, words = value.get("semitones"), value.get("words")
    if not isinstance(semitones, int) or isinstance(semitones, bool) or not semitones:
        return None
    if not isinstance(words, str) or not words.strip():
        return None
    return {"semitones": semitones, "words": words.strip()[:300]}


def _levels(row, a: dict, b: dict) -> dict[str, float] | None:
    """The level each song was rendered at, in dB: the worker's own record of it when the seam
    has one, else worked out as the worker does (`SongInfo.gain_db`) from the same loudness."""
    said = ((row["provenance"] or {}).get("settings") or {}).get("levels") or {}
    if isinstance(said, dict) and _finite(said.get("a_gain_db")) and _finite(
            said.get("b_gain_db")):
        return {"a_gain_db": float(said["a_gain_db"]), "b_gain_db": float(said["b_gain_db"])}
    return _song_levels(a, b)


def _song_levels(a: dict, b: dict) -> dict[str, float] | None:
    """Each song's `SongInfo.gain_db` from its loudness, or None when either is unknown."""
    gains = [worker_gain_db(song.get("loudness")) for song in (a, b)]
    if None in gains:
        return None
    return {"a_gain_db": gains[0], "b_gain_db": gains[1]}


def worker_gain_db(loudness: tuple[float, float] | None) -> float | None:
    """`SongInfo.gain_db` for this loudness (`analysis.song.level_db`, the one rule), rounded as
    `hosted_render.gain_db` rounds it, so preview playback and exported mixes match in loudness.
    None when the loudness is unknown or either number isn't finite (a silent file measures minus
    infinity), so the pair plays live rather than at a guess."""
    from selecta.analysis.song import level_db

    if loudness is None:
        return None
    lufs, peak = loudness
    if not (math.isfinite(lufs) and math.isfinite(peak)):
        return None
    return round(level_db(lufs, peak), 3)


def _finite(value: Any) -> bool:
    return (isinstance(value, int | float) and not isinstance(value, bool)
            and math.isfinite(value))


def _warp(value: Any) -> dict[str, list[float]] | None:
    if not isinstance(value, dict):
        return None
    output, source = value.get("output"), value.get("source")
    if (not isinstance(output, list) or not isinstance(source, list) or len(output) < 2
            or len(output) != len(source) or not all(map(_finite, [*output, *source]))):
        return None
    return {"output": [float(t) for t in output], "source": [float(t) for t in source]}


__all__ = ["FLAG", "LANES", "NoCloudCopy", "assets_of", "file_key", "keep_in_store", "look",
           "make", "pair_state", "prepared", "read_songs", "worker_gain_db"]
