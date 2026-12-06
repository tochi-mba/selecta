"""Name songs uploaded before their tags were read (`storage.name_from_tags`, T-20261129-9f92).

Until 2026-11-29 an upload was named from its file name alone ("013 Victony FRE$H" by "Unknown
artist"), with no album or genre; uploads since read the file's own tags (`catalogue_link`). This
pass names the older ones without the member uploading anything again:

1. The maintenance leader's `ask` (every `EVERY_S`) queues one `song.tags` job for each live
   catalogue song whose artist is still unknown and whose own upload is stored, at most `PER_RUN`
   a run. The job's idempotency key is the file's hash, so each file is read once, tags or not
   (a job the store retries is still one job). An upload since then whose file has no artist tag
   is read once more and keeps its name: one small job a file, never repeated.
2. A cpu-light worker downloads the stored original through the gateway, checks its hash and reads
   its tags in the upload sandbox (`sandbox.tags_in_sandbox`: the same child and limits as an
   upload's check, sniffed, never decoded): `workers.audio_handlers.song_tags`.
3. The gateway's applier reads the answer strictly (`sandbox._tags`) and, once the job's
   transaction has committed, names the song as uploading it again would
   (`catalogue_link._name_from_tags`): only while its artist is still unknown, so a name the
   member typed is never touched. Title, artist, album, genre and year land on the catalogue row,
   which is the song's row in the engine store for Cloud (`engine_store.songs`), so the mix ideas'
   genre families read the genre at once.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

import sqlalchemy as sa
from sqlalchemy.engine import Connection, Engine

from selecta import persistence

log = logging.getLogger(__name__)

FLAG = "storage.name_from_tags"
JOB_TYPE = "song.tags"
PER_RUN = 200
EVERY_S = 600.0


_KEY = "song-tags:"


def key_for(sha256: str) -> str:
    """A file's `song.tags` job: one a file, whatever it found, so each file is read once."""
    return _KEY + sha256.lower()


def wanted(conn: Connection, limit: int = PER_RUN) -> list[Any]:
    """Songs still named from a file name, each with a stored upload of its own that no
    `song.tags` job has read yet: (workspace_id, song_id, sha256, original_key), oldest upload
    first, one a file. An upload is the song's when its hash is the song's own or one of the
    song's other known hashes (`upload_identity`)."""
    from selecta.local_media.hashes_schema import local_song_hashes
    from selecta.local_media.schema import local_songs
    from selecta.storage.catalogue_link import UNKNOWN_ARTIST
    from selecta.storage.schema import assets
    from selecta.work.schema import jobs

    asked = sa.exists().where(
        jobs.c.workspace_id == assets.c.workspace_id, jobs.c.type == JOB_TYPE,
        jobs.c.idempotency_key == sa.literal(_KEY) + assets.c.sha256)
    own = assets.join(local_songs, sa.and_(
        local_songs.c.workspace_id == assets.c.workspace_id,
        local_songs.c.content_sha256 == assets.c.sha256))
    other = assets.join(local_song_hashes, sa.and_(
        local_song_hashes.c.workspace_id == assets.c.workspace_id,
        local_song_hashes.c.content_sha256 == assets.c.sha256)).join(
        local_songs, sa.and_(local_songs.c.workspace_id == local_song_hashes.c.workspace_id,
                             local_songs.c.id == local_song_hashes.c.song_id))
    found: dict[tuple[str, str], Any] = {}
    rows = [row for joined in (own, other) for row in conn.execute(
        sa.select(assets.c.workspace_id, local_songs.c.id.label("song_id"), assets.c.sha256,
                  assets.c.original_key, assets.c.created_at, assets.c.id.label("asset_id"))
        .select_from(joined)
        .where(assets.c.deleted_at.is_(None), local_songs.c.deleted_at.is_(None),
               local_songs.c.artist == UNKNOWN_ARTIST, ~asked)
        .order_by(assets.c.created_at, assets.c.id)
        .limit(limit))]
    for row in sorted(rows, key=lambda row: (row.created_at, row.asset_id)):
        found.setdefault((row.workspace_id, row.sha256.lower()), row)
    return list(found.values())[:limit]


def ask(engine: Engine, store, *, limit: int = PER_RUN) -> int:
    """Queue a `song.tags` job for each song `wanted` names; how many were new."""
    from selecta.scheduling.policy import Lane
    from selecta.work.enqueue import JobSpec

    with persistence.transaction(engine) as conn:
        rows = wanted(conn, limit)
    made = 0
    for row in rows:
        spec = JobSpec(
            workspace_id=row.workspace_id, type=JOB_TYPE, idempotency_key=key_for(row.sha256),
            lane=Lane.STANDARD,
            input_ref={"objects": [row.original_key], "source_sha256": row.sha256.lower(),
                       "song_id": int(row.song_id)})
        made += 1 if store.enqueue(spec).created else 0
    return made


def name(engine: Engine, workspace_id: str, song_id: int, sha256: str,
         tags: Mapping[str, str]) -> bool:
    """Name one song from its file's tags while its artist is still unknown; True when named. A
    tag with no title keeps the title its upload's file name gave."""
    from selecta.local_media.schema import local_songs
    from selecta.storage.catalogue_link import UNKNOWN_ARTIST, _name_from_tags
    from selecta.storage.schema import assets, upload_sessions

    with persistence.transaction(engine, workspace_id) as conn:
        song = conn.execute(sa.select(local_songs.c.title, local_songs.c.artist).where(
            local_songs.c.workspace_id == workspace_id, local_songs.c.id == song_id,
            local_songs.c.deleted_at.is_(None))).first()
        if song is None or song.artist != UNKNOWN_ARTIST:
            return False
        file_name = conn.execute(
            sa.select(upload_sessions.c.display_name)
            .select_from(assets.join(upload_sessions, sa.and_(
                upload_sessions.c.id == assets.c.id,
                upload_sessions.c.workspace_id == assets.c.workspace_id)))
            .where(assets.c.workspace_id == workspace_id, assets.c.sha256 == sha256)
            .order_by(assets.c.created_at).limit(1)).scalar()
        _name_from_tags(conn, workspace_id, song_id, file_name or song.title, dict(tags))
        after = conn.execute(sa.select(local_songs.c.artist).where(
            local_songs.c.workspace_id == workspace_id, local_songs.c.id == song_id)).scalar()
    return after != UNKNOWN_ARTIST


def applier(engine: Engine):
    """The gateway's `ResultApplier` for `song.tags` (`JobStore.register_applier`): a garbled
    answer fails the job; good tags name the song once the job's transaction has committed."""
    from selecta.persistence import after_commit
    from selecta.storage.sandbox import _tags
    from selecta.work.errors import ResultRejected

    def apply(conn: Connection, job: Any, result: Any, _context: Any) -> None:
        ref = job.input_ref if isinstance(job.input_ref, Mapping) else {}
        song_id, sha256 = ref.get("song_id"), ref.get("source_sha256")
        if isinstance(song_id, bool) or not isinstance(song_id, int) or not isinstance(sha256,
                                                                                       str):
            raise ResultRejected("A song's tags job names no song.", "engine_bug")
        found = result.get("tags") if isinstance(result, Mapping) else "garbled"
        if found is not None and not isinstance(found, Mapping):
            raise ResultRejected("A song's tags came back garbled.", "engine_bug")
        tags = _tags(found)
        if not tags or not tags.get("artist"):
            return  # nothing to name it by: it keeps its name, and is not asked again
        workspace_id = job.workspace_id

        def named() -> None:
            try:
                name(engine, workspace_id, song_id, sha256, tags)
            except Exception:  # noqa: BLE001 - a name is never worth a failed job
                log.exception("song.tags could not name song %s", song_id)

        after_commit(conn, named)

    return apply


__all__ = ["EVERY_S", "FLAG", "JOB_TYPE", "PER_RUN", "applier", "ask", "key_for", "name",
           "wanted"]
