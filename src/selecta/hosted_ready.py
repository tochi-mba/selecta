"""Which of a handful of uploaded songs are ready to mix, for Upload music (`cloud.upload_pipeline`).

Upload music follows the songs one upload added until each is ready, so it asks about those songs
only, never the whole library: `hosted_render.songs_status` reads every song an account has (and
works out copies and recordings across all of them), which is far too much to ask every few
seconds while a 5,000-song upload is analysed.

A song is ready to mix once its analysis exists, which is exactly what a server mix plans from
(`hosted_render.plan_mix`): there is no later step a song waits on, so "analysed" and "ready to
mix" are one fact here. A song over `hosted_limits.MAX_SONG_S` is never analysed and says so
(`too_long`); one whose analysis ended without a result is `failed`; anything else is `working`.

Each answer also carries the song's name as the catalogue keeps it (its own tags, read when the
upload was checked, `storage.catalogue_link`), so the page can group what just became ready by
album and list songs by artist and title. Only the caller's own workspace is read: an id from
another account is simply not in the answer, exactly like a made-up one.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from sqlalchemy.engine import Engine

from selecta import hosted_limits
from selecta.hosted_render import ANALYSE, analysis_hash
from selecta.persistence import transaction
from selecta.storage.catalogue_link import UNKNOWN_ARTIST
from selecta.storage.schema import assets
from selecta.work.schema import artifacts, jobs

# songs one question may name: a page asks about the songs still being analysed, a few hundred at
# a time, oldest first
MOST = 300
_ENDED_BADLY = ("failed", "cancelled", "quarantined", "blocked", "cancel_requested")


def _state(done: bool, job_state: str | None, duration_s: float | None) -> str:
    if done:
        return "ready"
    if hosted_limits.too_long(duration_s):
        return "too_long"
    if job_state == "succeeded":
        # its output is not visible yet, or was evicted and is made again on the next ask
        return "ready"
    if job_state in _ENDED_BADLY:
        return "failed"
    return "working"


def songs_ready(engine: Engine, workspace_id: str, ids: Sequence[str]) -> dict[str, Any]:
    """Where each named song stands, and how many are in each state.

    Answers::

        {"songs": [{"id", "state": "ready" | "working" | "failed" | "too_long",
                    "title"?, "artist"?, "album"?, "song_id"?}],
         "counts": {"ready", "working", "failed", "too_long"}}

    Songs come back in the order asked. An id this workspace has no song for is left out.
    """
    from selecta.local_media.schema import local_songs

    wanted = list(dict.fromkeys(ids))[:MOST]
    if not wanted:
        return {"songs": [], "counts": {"ready": 0, "working": 0, "failed": 0, "too_long": 0}}
    with transaction(engine, workspace_id) as conn:
        found = {
            row.id: row
            for row in conn.execute(
                sa.select(assets.c.id, assets.c.sha256, assets.c.duration_s).where(
                    assets.c.workspace_id == workspace_id,
                    assets.c.deleted_at.is_(None),
                    assets.c.id.in_(wanted),
                )
            )
        }
        digests = {asset_id: analysis_hash(row.sha256) for asset_id, row in found.items()}
        hashes = list(dict.fromkeys(digests.values()))
        # a read only: unlike the hosted card's lookup, asking here never marks an analysis used
        made = set(conn.execute(
            sa.select(artifacts.c.input_hash).where(
                artifacts.c.workspace_id == workspace_id,
                artifacts.c.kind == "analysis",
                artifacts.c.input_hash.in_(hashes),
            )
        ).scalars()) if hashes else set()
        latest: dict[str, str] = {}
        missing = [digest for digest in hashes if digest not in made]
        if missing:
            for row in conn.execute(
                sa.select(jobs.c.idempotency_key, jobs.c.state)
                .where(jobs.c.workspace_id == workspace_id, jobs.c.type == ANALYSE,
                       jobs.c.idempotency_key.in_(missing))
                .order_by(jobs.c.created_at.desc(), jobs.c.id.desc())
            ):
                latest.setdefault(str(row.idempotency_key), str(row.state))
        shas = list({str(row.sha256).lower() for row in found.values()})
        names = {
            str(row.content_sha256): row
            for row in conn.execute(
                sa.select(local_songs.c.id, local_songs.c.content_sha256, local_songs.c.title,
                          local_songs.c.artist, local_songs.c.album)
                .where(local_songs.c.workspace_id == workspace_id,
                       local_songs.c.deleted_at.is_(None),
                       local_songs.c.content_sha256.in_(shas))
            )
        } if shas else {}
    songs: list[dict[str, Any]] = []
    counts = {"ready": 0, "working": 0, "failed": 0, "too_long": 0}
    for asset_id in wanted:
        row = found.get(asset_id)
        if row is None:
            continue
        digest = digests[asset_id]
        state = _state(digest in made, latest.get(digest), row.duration_s)
        counts[state] += 1
        entry: dict[str, Any] = {"id": asset_id, "state": state}
        named = names.get(str(row.sha256).lower())
        if named is not None:
            entry.update(song_id=int(named.id), title=named.title)
            # a song named from its file name alone has no artist to give
            if named.artist and named.artist != UNKNOWN_ARTIST:
                entry["artist"] = named.artist
            if named.album:
                entry["album"] = named.album
        songs.append(entry)
    return {"songs": songs, "counts": counts}


__all__ = ["MOST", "songs_ready"]
