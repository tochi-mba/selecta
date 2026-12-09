"""Reads and writes for the metadata-only song catalogue (ADR-0458).

Every function takes the caller's connection and `workspace_id`, so row-level security and the
`WHERE workspace_id = ...` filter both apply. Identity is `(workspace_id, content_sha256)`:
registering the same hash again updates the display metadata and returns the same id, so the
same file imported on two devices resolves to one entry. A different hash whose normalised
title and artist match an existing song, with a length within a few seconds, is a version of
that song: marked `duplicate_of` its primary, never merged, and never listed on its own
(`versions.py`, ADR-0469 amendment 2).

No raw path ever reaches this module: `register_songs` refuses any song dict with a key that
contains "path", as defence in depth behind the API models' `extra="forbid"`.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

import sqlalchemy as sa
from sqlalchemy.engine import Connection

from selecta.local_media import versions
from selecta.local_media.hashes_schema import local_song_hashes
from selecta.local_media.schema import local_song_availability, local_songs
from selecta.persistence import db_now
from selecta.storage.catalogue_link import clean_names, clean_titles_on, tidy_title

# The metadata a registration may carry, besides the required identity fields.
OPTIONAL_FIELDS = ("album", "genre", "release_year", "duration_s", "codec", "sample_rate")
KEPT_UNLESS_SAID = ("genre", "release_year", "duration_s", "codec", "sample_rate")
"""Fields a registration that leaves them out does not clear (`register_songs`): left out means
not known to that device, never "has none"."""
FILLED = ("genre", "release_year")
"""What a `fill_only` registration may fill, and only where the song has none yet."""

# Availability is a device observation, not a permanent assertion. If a browser does not
# refresh its report, stop promising that its copy is still playable after 30 days. The next
# successful device sync makes the tracks requestable again without changing catalogue identity.
AVAILABILITY_TTL_SECONDS = 30 * 24 * 60 * 60


def normalised(text: str) -> str:
    """Case-folded with whitespace collapsed, for duplicate marking only, never for identity."""
    return " ".join(text.split()).casefold()


def _refuse_paths(song: Mapping[str, Any]) -> None:
    for key in song:
        if "path" in str(key).casefold():
            raise ValueError(
                f"a song registration may not carry {key!r}: raw paths never reach Cloud"
            )


def _song_json(row: Any) -> dict[str, Any]:
    return {
        "id": int(row.id),
        "content_sha256": row.content_sha256,
        "title": row.title,
        "artist": row.artist,
        "album": row.album,
        "genre": getattr(row, "genre", None),
        "release_year": getattr(row, "release_year", None),
        "duration_s": row.duration_s,
        "codec": row.codec,
        "sample_rate": row.sample_rate,
        "duplicate_of": int(row.duplicate_of) if row.duplicate_of is not None else None,
        "never": bool(row.never_play),
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }


def register_songs(
    conn: Connection,
    workspace_id: str,
    songs: Sequence[Mapping[str, Any]],
    *,
    audio_ids: bool = False,
) -> list[dict[str, Any]]:
    """Upsert each song by `(workspace_id, content_sha256)` and answer, in order, with
    `{"song_id", "content_sha256"}` plus `"duplicate_of"` where the file is a version of a song
    already here (same normalised title and artist, length within a few seconds). Identical
    bytes are always the same entry. Re-registering a soft-deleted hash restores it. Genre, year,
    length, codec and sample rate a registration leaves out stay as they were (`KEPT_UNLESS_SAID`).
    A `fill_only` song (tags read again by a device) only fills a live song's blank genre and
    year (`FILLED`), never makes, restores or renames one, and gets no answer.

    With `audio_ids` (`library.audio_identity`), a song may carry a checked `audio_id`, and a
    file hash is also found among a song's other known hashes (`local_song_hashes`). A new file
    hash whose audio id exactly one live song has is that song with new bytes (`_same_audio`);
    anything less certain is a new song, as before. Without it, `audio_id` is ignored entirely.

    Two devices importing the same file at once both land on the one entry: a losing insert is
    rolled back to its savepoint and read again, so the request never fails on the unique key."""
    for song in songs:
        _refuse_paths(song)
    if audio_ids:
        _take_turn(conn, workspace_id)
    now = db_now(conn)
    groups = versions.primaries(conn, workspace_id)
    answers: list[dict[str, Any]] = []
    for song in songs:
        sha = str(song["content_sha256"]).lower()
        if song.get("fill_only"):
            # tags read again for a song already sent: fill its blanks, answer nothing new
            known = _by_hash(conn, workspace_id, sha)
            given = {name: song.get(name) for name in FILLED if song.get(name) is not None}
            if known is not None and given:
                conn.execute(
                    local_songs.update()
                    .where(local_songs.c.workspace_id == workspace_id)
                    .where(local_songs.c.id == known.id)
                    .where(local_songs.c.deleted_at.is_(None))
                    .values(updated_at=now, **{
                        name: sa.func.coalesce(local_songs.c[name], value)
                        for name, value in given.items()}))
            continue
        artist = str(song["artist"])
        # "019 - Tiesto - Beautiful Places" by Tiesto is stored as "Beautiful Places"
        title = tidy_title(str(song["title"]), artist)
        if clean_titles_on():
            # `library.clean_titles`: a device that sent its tags as they were
            title, artist = clean_names(title, artist)
        fields = {name: song.get(name) for name in OPTIONAL_FIELDS}
        audio = (song.get("audio_id") or None) if audio_ids else None
        existing = _by_hash(conn, workspace_id, sha)
        if existing is None and audio_ids:
            existing = _by_known_hash(conn, workspace_id, sha)
            if existing is None and audio is not None:
                existing = _same_audio(conn, workspace_id, audio, sha, now)
        if existing is None:
            duration = song.get("duration_s")
            duplicate_of = groups.match(title, artist, duration)
            try:
                with conn.begin_nested():
                    made = conn.execute(
                        local_songs.insert().values(
                            workspace_id=workspace_id,
                            content_sha256=sha,
                            title=title,
                            artist=artist,
                            duplicate_of=duplicate_of,
                            created_at=now,
                            updated_at=now,
                            **fields,
                            **({"audio_id": audio} if audio is not None else {}),
                        )
                    )
            except sa.exc.IntegrityError:
                existing = _by_hash(conn, workspace_id, sha)
                if existing is None:
                    raise
            else:
                song_id = int(made.inserted_primary_key[0])
                if duplicate_of is None:
                    groups.add(song_id, title, artist, duration)
        if existing is not None:
            # an older song learns its audio id the next time a device registers it; one it
            # already has is never replaced by a device's claim
            fill = {"audio_id": audio} if audio is not None and existing.audio_id is None else {}
            # a registration that does not say a genre or year (an older device, a file with no
            # such tag) leaves the one already known: an upload's tags are never wiped by it
            changed = {name: value for name, value in fields.items()
                       if value is not None or name not in KEPT_UNLESS_SAID}
            conn.execute(
                local_songs.update()
                .where(local_songs.c.workspace_id == workspace_id)
                .where(local_songs.c.id == existing.id)
                .values(
                    title=title, artist=artist, deleted_at=None, updated_at=now, **changed, **fill
                )
            )
            song_id, duplicate_of = int(existing.id), existing.duplicate_of
        answer = {"song_id": song_id, "content_sha256": sha}
        if duplicate_of is not None:
            answer["duplicate_of"] = int(duplicate_of)
        answers.append(answer)
    return answers


_ROW = (local_songs.c.id, local_songs.c.duplicate_of, local_songs.c.audio_id)


def _by_hash(conn: Connection, workspace_id: str, sha: str) -> Any:
    return conn.execute(
        sa.select(*_ROW)
        .where(local_songs.c.workspace_id == workspace_id)
        .where(local_songs.c.content_sha256 == sha)
    ).first()


def _by_known_hash(conn: Connection, workspace_id: str, sha: str) -> Any:
    """The song an earlier registration already recorded this file hash for."""
    return conn.execute(
        sa.select(*_ROW)
        .select_from(
            local_song_hashes.join(
                local_songs,
                sa.and_(
                    local_songs.c.workspace_id == local_song_hashes.c.workspace_id,
                    local_songs.c.id == local_song_hashes.c.song_id,
                ),
            )
        )
        .where(local_song_hashes.c.workspace_id == workspace_id)
        .where(local_song_hashes.c.content_sha256 == sha)
    ).first()


def _same_audio(conn: Connection, workspace_id: str, audio_id: str, sha: str, now: float) -> Any:
    """The one live song of this workspace with this audio id, now also known by `sha`; None
    when there is no such song, more than one, or the only one was deleted. A wrong merge loses
    a member's data and a missed one only costs a re-measure, so only an exact single match
    merges. The song's own hash stays: an uploaded copy is stored under it, and shared
    measurements are keyed by the hash the server verified (docs/engineering/audio-identity.md)."""
    rows = conn.execute(
        sa.select(*_ROW, local_songs.c.deleted_at)
        .where(local_songs.c.workspace_id == workspace_id)
        .where(local_songs.c.audio_id == audio_id)
        .limit(2)
    ).all()
    if len(rows) != 1 or rows[0].deleted_at is not None:
        return None
    try:
        with conn.begin_nested():
            conn.execute(
                local_song_hashes.insert().values(
                    workspace_id=workspace_id,
                    content_sha256=sha,
                    song_id=int(rows[0].id),
                    created_at=now,
                )
            )
    except sa.exc.IntegrityError:
        # another registration recorded it first; that one is the answer
        return _by_known_hash(conn, workspace_id, sha)
    return rows[0]


def _take_turn(conn: Connection, workspace_id: str) -> None:
    """Registrations of one workspace take turns, so "is this hash known, as a song's own or as
    one of its others?" and the write that follows can't interleave with another device's. On
    PostgreSQL a transaction lock per workspace; SQLite's writers already queue."""
    if conn.dialect.name != "postgresql":
        return
    digest = hashlib.sha256(f"local_songs.register:{workspace_id}".encode()).digest()
    key = int.from_bytes(digest[:8], "big", signed=True)
    conn.execute(sa.text("SELECT pg_advisory_xact_lock(:key)"), {"key": key})


def song_for_hash(conn: Connection, workspace_id: str, sha: str, *, audio_ids: bool) -> Any:
    """The song row (id, duplicate_of, audio_id) this file hash names in this workspace, as its
    own hash or, with `audio_ids`, one of its others; None when it names none."""
    found = _by_hash(conn, workspace_id, sha)
    if found is None and audio_ids:
        found = _by_known_hash(conn, workspace_id, sha)
    return found


def list_songs(
    conn: Connection, workspace_id: str, *, after: int = 0, limit: int = 50
) -> tuple[list[dict[str, Any]], int | None]:
    """A page of the workspace's songs (not deleted), id order, and the cursor for the next.
    Versions are included, each with `duplicate_of`, because a browser must know which file it
    holds; the browser shows one row per song (web/src/cloud/songVersions.ts)."""
    rows = conn.execute(
        sa.select(local_songs)
        .where(local_songs.c.workspace_id == workspace_id)
        .where(local_songs.c.deleted_at.is_(None))
        .where(local_songs.c.id > after)
        .order_by(local_songs.c.id)
        .limit(limit + 1)
    ).all()
    visible = rows[:limit]
    next_after = int(visible[-1].id) if len(rows) > limit and visible else None
    return [_song_json(row) for row in visible], next_after


def get_song(conn: Connection, workspace_id: str, song_id: int) -> dict[str, Any] | None:
    row = conn.execute(
        sa.select(local_songs)
        .where(local_songs.c.workspace_id == workspace_id)
        .where(local_songs.c.id == song_id)
        .where(local_songs.c.deleted_at.is_(None))
    ).first()
    return None if row is None else _song_json(row)


def soft_delete(conn: Connection, workspace_id: str, song_id: int) -> bool:
    """Mark a song deleted; its availability rows stay for a later re-import to reuse. True when
    this call deleted it, False when it was already deleted or never existed here."""
    changed = conn.execute(
        local_songs.update()
        .where(local_songs.c.workspace_id == workspace_id)
        .where(local_songs.c.id == song_id)
        .where(local_songs.c.deleted_at.is_(None))
        .values(deleted_at=db_now(conn), updated_at=db_now(conn))
    )
    return changed.rowcount > 0


class NeverConflict(Exception):
    """A "Never play" change was refused whole: some songs are gone, or changed since they were
    shown (another tab or device). Nothing was changed."""

    def __init__(self, missing: list[int], stale: list[int]) -> None:
        super().__init__(f"missing {missing}, changed {stale}")
        self.missing = missing
        self.stale = stale


def set_never(
    conn: Connection, workspace_id: str, entries: list[tuple[int, bool]], never: bool
) -> list[int]:
    """Set "Never play" to `never` on exactly these songs, all or none.

    Each entry pairs a song id with the value the caller was showing. If any song is gone, or its
    value differs from what was shown, nothing changes and `NeverConflict` names them. Returns the
    ids this call really changed (a song already at `never` is left alone and not listed)."""
    ids = [song_id for song_id, _ in entries]
    rows = conn.execute(
        sa.select(local_songs.c.id, local_songs.c.never_play)
        .where(local_songs.c.workspace_id == workspace_id)
        .where(local_songs.c.id.in_(ids))
        .where(local_songs.c.deleted_at.is_(None))
    ).all()
    found = {int(row.id): bool(row.never_play) for row in rows}
    missing = [song_id for song_id in ids if song_id not in found]
    stale = [song_id for song_id, seen in entries if song_id in found and found[song_id] != seen]
    if missing or stale:
        raise NeverConflict(missing, stale)
    changed = [song_id for song_id in ids if found[song_id] != never]
    if changed:
        conn.execute(
            local_songs.update()
            .where(local_songs.c.workspace_id == workspace_id)
            .where(local_songs.c.id.in_(changed))
            .values(never_play=never, updated_at=db_now(conn))
        )
    return changed


def exists(conn: Connection, workspace_id: str, song_id: int) -> bool:
    return (
        conn.execute(
            sa.select(local_songs.c.id)
            .where(local_songs.c.workspace_id == workspace_id)
            .where(local_songs.c.id == song_id)
        ).first()
        is not None
    )


def set_availability(
    conn: Connection,
    workspace_id: str,
    device_id: str,
    present_ids: Iterable[int],
    absent_ids: Iterable[int],
) -> dict[str, int]:
    """Record one device's report. Ids the workspace doesn't hold are ignored, so a stale page
    can't make rows for someone else's songs; the answer says how many rows were written."""
    now = db_now(conn)
    wanted = {int(song_id): True for song_id in present_ids}
    wanted.update({int(song_id): False for song_id in absent_ids})
    known = {
        int(row.id)
        for row in conn.execute(
            sa.select(local_songs.c.id)
            .where(local_songs.c.workspace_id == workspace_id)
            .where(local_songs.c.id.in_(list(wanted)))
        )
    }
    written = {"present": 0, "absent": 0, "ignored": len(set(wanted) - known)}
    for song_id, present in wanted.items():
        if song_id not in known:
            continue
        conn.execute(
            local_song_availability.delete()
            .where(local_song_availability.c.workspace_id == workspace_id)
            .where(local_song_availability.c.song_id == song_id)
            .where(local_song_availability.c.device_id == device_id)
        )
        conn.execute(
            local_song_availability.insert().values(
                workspace_id=workspace_id,
                song_id=song_id,
                device_id=device_id,
                present=present,
                reported_at=now,
            )
        )
        written["present" if present else "absent"] += 1
    return written


def replace_device_availability(
    conn: Connection,
    workspace_id: str,
    device_id: str,
    present_ids: Iterable[int],
    absent_ids: Iterable[int],
) -> dict[str, int]:
    """Record one device's FULL picture: besides the named present and absent songs, every song
    it claimed present before but no longer names is now absent. A partial page keeps using
    `set_availability`; a snapshot report comes here so stale claims cannot outlive the report."""
    present = {int(song_id) for song_id in present_ids}
    claimed = {
        int(row.song_id)
        for row in conn.execute(
            sa.select(local_song_availability.c.song_id)
            .where(local_song_availability.c.workspace_id == workspace_id)
            .where(local_song_availability.c.device_id == device_id)
            .where(local_song_availability.c.present.is_(True))
        )
    }
    absent = {int(song_id) for song_id in absent_ids} | (claimed - present)
    return set_availability(conn, workspace_id, device_id, present, absent - present)


def device_holdings(conn: Connection, workspace_id: str, device_id: str) -> list[int]:
    """The catalogue ids one device reported it can open, from reports still inside the freshness
    window (ADR-0475: holdings are ids per device, never a path or a name)."""
    fresh_after = db_now(conn) - AVAILABILITY_TTL_SECONDS
    rows = conn.execute(
        sa.select(local_song_availability.c.song_id)
        .join(
            local_songs,
            sa.and_(
                local_songs.c.id == local_song_availability.c.song_id,
                local_songs.c.workspace_id == local_song_availability.c.workspace_id,
            ),
        )
        .where(local_song_availability.c.workspace_id == workspace_id)
        .where(local_song_availability.c.device_id == device_id)
        .where(local_song_availability.c.present.is_(True))
        .where(local_song_availability.c.reported_at >= fresh_after)
        .where(local_songs.c.deleted_at.is_(None))
        .order_by(local_song_availability.c.song_id)
    )
    return [int(row.song_id) for row in rows]


def holding_counts(conn: Connection, workspace_id: str) -> dict[str, dict[str, Any]]:
    """For each device with a fresh positive report: how many songs it holds and when it last
    reported, so another device can say what that device is able to play."""
    fresh_after = db_now(conn) - AVAILABILITY_TTL_SECONDS
    rows = conn.execute(
        sa.select(
            local_song_availability.c.device_id,
            sa.func.count().label("songs"),
            sa.func.max(local_song_availability.c.reported_at).label("reported_at"),
        )
        .join(
            local_songs,
            sa.and_(
                local_songs.c.id == local_song_availability.c.song_id,
                local_songs.c.workspace_id == local_song_availability.c.workspace_id,
            ),
        )
        .where(local_song_availability.c.workspace_id == workspace_id)
        .where(local_song_availability.c.present.is_(True))
        .where(local_song_availability.c.reported_at >= fresh_after)
        .where(local_songs.c.deleted_at.is_(None))
        .group_by(local_song_availability.c.device_id)
    )
    return {
        str(row.device_id): {"songs": int(row.songs), "reported_at": float(row.reported_at)}
        for row in rows
    }


def availability_counts(
    conn: Connection, workspace_id: str, song_ids: Iterable[int]
) -> dict[int, int]:
    """Count devices with a recent positive report; stale reports no longer mean playable."""
    wanted = [int(song_id) for song_id in song_ids]
    if not wanted:
        return {}
    fresh_after = db_now(conn) - AVAILABILITY_TTL_SECONDS
    rows = conn.execute(
        sa.select(
            local_song_availability.c.song_id,
            sa.func.count().label("devices"),
        )
        .where(local_song_availability.c.workspace_id == workspace_id)
        .where(local_song_availability.c.song_id.in_(wanted))
        .where(local_song_availability.c.present.is_(True))
        .where(local_song_availability.c.reported_at >= fresh_after)
        .group_by(local_song_availability.c.song_id)
    )
    return {int(row.song_id): int(row.devices) for row in rows}


def set_aside_of(conn: Connection, workspace_id: str, song_ids: Iterable[int]) -> set[int]:
    """The songs among these the member set aside ("Is it music?" answered no, kept with their
    corrections in the engine store's `song_overrides`). A database without that table or
    column (an engine store not made yet) has none."""
    from selecta.engine_store.schema import song_overrides

    wanted = [int(song_id) for song_id in song_ids]
    if not wanted:
        return set()
    try:
        with conn.begin_nested():
            rows = conn.execute(
                sa.select(song_overrides.c.song_id)
                .where(song_overrides.c.workspace_id == workspace_id)
                .where(song_overrides.c.song_id.in_(wanted))
                .where(song_overrides.c.is_music.is_(False))
            ).scalars()
            return {int(song_id) for song_id in rows}
    except sa.exc.DBAPIError:
        return set()


# Ids per query: one catalogue page, and safely under SQLite's bound-variable limit.
CLOUD_COPIES_BATCH = 1000


def cloud_copies(
    conn: Connection, workspace_id: str, song_ids: Iterable[int]
) -> dict[int, dict[str, Any]]:
    """Each song's copy in the cloud library: a live upload of this workspace whose file hash is
    the song's own or one of its other known hashes (`local_song_hashes`). One indexed query per
    thousand ids, never one per song. A song kept twice ("Keep another copy") is one entry: the
    oldest upload's id and format, every copy's bytes summed and `copies` counted. Venue uploads
    are a business's own and never count, nor does another workspace's upload of the same bytes."""
    from selecta.storage.schema import assets

    wanted = sorted({int(song_id) for song_id in song_ids})
    found: dict[int, dict[str, Any]] = {}
    for start in range(0, len(wanted), CLOUD_COPIES_BATCH):
        batch = wanted[start : start + CLOUD_COPIES_BATCH]
        # every hash of every song in the batch: its own and the others recorded for it
        hashes = sa.union(
            sa.select(local_songs.c.id.label("song_id"), local_songs.c.content_sha256.label("sha"))
            .where(local_songs.c.workspace_id == workspace_id, local_songs.c.id.in_(batch)),
            sa.select(local_song_hashes.c.song_id, local_song_hashes.c.content_sha256.label("sha"))
            .where(
                local_song_hashes.c.workspace_id == workspace_id,
                local_song_hashes.c.song_id.in_(batch),
            ),
        ).subquery()
        # the IN keeps the assets read on its (workspace, sha256) index: a plain join lets SQLite
        # walk every upload of the workspace against the id list instead
        rows = conn.execute(
            sa.select(hashes.c.song_id, assets.c.id, assets.c.size, assets.c.format)
            .join(assets, assets.c.sha256 == hashes.c.sha)
            .where(
                assets.c.workspace_id == workspace_id,
                assets.c.sha256.in_(sa.select(hashes.c.sha)),
                assets.c.deleted_at.is_(None),
                assets.c.venue_id.is_(None),
            )
            .order_by(hashes.c.song_id, assets.c.created_at, assets.c.id)
        )
        # an upload has one hash and the union lists each (song, hash) once, so each upload
        # comes once per song
        for row in rows:
            song_id = int(row.song_id)
            entry = found.get(song_id)
            if entry is None:
                found[song_id] = {
                    "asset_id": row.id, "bytes": int(row.size), "format": row.format, "copies": 1,
                }
            else:
                entry["bytes"] += int(row.size)
                entry["copies"] += 1
    return found


__all__ = [
    "AVAILABILITY_TTL_SECONDS",
    "CLOUD_COPIES_BATCH",
    "availability_counts",
    "cloud_copies",
    "device_holdings",
    "holding_counts",
    "exists",
    "get_song",
    "list_songs",
    "normalised",
    "register_songs",
    "replace_device_availability",
    "set_aside_of",
    "set_availability",
    "soft_delete",
    "song_for_hash",
]
