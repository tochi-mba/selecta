"""The account's harmonic sweep: every measured song compared with every other, a few at a time
(`cloud.harmonic_matches`; docs/engineering/engine-store-discovery.md).

The Desktop's exhaustive sweep (`discovery.sweep`) compares the songs a caller names, pair by
pair, and marks each pair. A Cloud account's songs are measured by the cloud studio (an upload)
or by the member's device (`cloud.device_analysis`), never by the browser that opens Harmonic
matches, so here the server chooses the songs itself, from every song the account has facts for:

- A song is *ready* when it is live in the catalogue, not another file of a song, not set aside,
  and has facts (`analysis`) with a known length. Its *stamp* names those facts (`stamp_of`).
- A song is *swept* when `discovery_swept` holds it with its current stamp: it has been compared
  with every song swept before it. Every pair of swept songs has therefore been compared, with
  one row per song rather than one per pair.
- `catch_up` takes the ready songs not swept yet, lowest id first, compares each with every swept
  song (`discovery.sweep_many`, the Desktop's answer for each pair) and writes its links and its
  mark in one write, until its time is up. A song whose facts change loses its mark and is
  compared again; one whose arrays can't be read is marked `unreadable:` so it isn't tried on
  every call, and is tried again once its facts change.

Two calls at once (two tabs, two API instances) can't leave a pair uncompared: a song is only
marked when every song marked at that moment is one it was compared with, checked inside the
write, which PostgreSQL holds under a per-workspace advisory lock. Otherwise the song keeps its
links and stays unmarked for the next call. Links are only ever added, never moved or removed,
as on the Desktop.

Only the ordered harmonic sequences are kept, the kind Harmonic matches lists, at most
`MOST_PER_SONG` for each song swept (its closest), so a library of songs on the same four chords
can't fill the account with links nobody can hear: the Desktop also finds tonal-profile cousins,
which nothing reads, and keeps every sequence. numpy and the database only: no audio library.
"""

from __future__ import annotations

import hashlib
import json
import threading
import time
from collections import OrderedDict
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import sqlalchemy as sa

from selecta.engine_store import EngineStore, upsert
from selecta.engine_store.schema import analysis, discovery_swept, seam_book, song_overrides
from selecta.local_media.schema import local_songs
from selecta.storage.artifacts import ArtifactStore

VERSION = 1
"""Part of every stamp: changing how songs are compared marks every song for comparing again."""
UNREADABLE = "unreadable:"
MOST_PER_SONG = 25
"""The closest links a song keeps from its comparison with the songs swept before it."""
BUDGET_S = 2.5
"""A call starts no new song after this long, so it answers in a few seconds."""
MOST_LOADS = 240
"""Songs' arrays one call reads, in parallel; a cold cache fills over a few calls."""
READERS = 8
CACHE_SONGS = 6000
"""Songs' prepared chroma kept in this process (about 6 kB each), across workspaces."""

Sheet = Any  # discovery.sweep_many.Sheet, imported when a sweep runs


def stamp_of(row: Any) -> str:
    """What a song's facts are, as far as comparing it goes: its artist and length (the sweep's
    fingerprint has them) and which measurement it is (version, implementation, source, when),
    so a song measured again is compared again."""
    named = [VERSION, row["artist"], row["duration"], row["version"], row["implementation"],
             row["source"], row["analysed_at"]]
    return hashlib.sha256(json.dumps(named, default=str).encode()).hexdigest()[:40]


def _ready_query(store: EngineStore) -> sa.Select:
    aside = sa.and_(
        song_overrides.c.song_id == local_songs.c.id,
        song_overrides.c.workspace_id == local_songs.c.workspace_id,
    )
    joined = local_songs.join(
        analysis,
        sa.and_(
            analysis.c.song_id == local_songs.c.id,
            analysis.c.workspace_id == local_songs.c.workspace_id,
        ),
    ).outerjoin(song_overrides, aside)
    return (
        sa.select(
            local_songs.c.id,
            local_songs.c.artist,
            local_songs.c.duration_s.label("duration"),
            analysis.c.version,
            analysis.c.implementation,
            analysis.c.source,
            analysis.c.analysed_at,
        )
        .select_from(joined)
        .where(
            store.mine(local_songs),
            local_songs.c.deleted_at.is_(None),
            local_songs.c.duplicate_of.is_(None),
            local_songs.c.duration_s.is_not(None),
            analysis.c.error.is_(None),
            sa.or_(song_overrides.c.is_music.is_(None), song_overrides.c.is_music.is_not(False)),
        )
    )


def ready(store: EngineStore) -> dict[int, str]:
    """Every song the sweep may compare, with its stamp."""
    with store.read() as connection:
        rows = connection.execute(_ready_query(store)).mappings().all()
    return {int(row["id"]): stamp_of(row) for row in rows}


def swept(store: EngineStore) -> dict[int, str]:
    """Every mark: a song's id and the stamp it was compared with (or `unreadable:` and it)."""
    with store.read() as connection:
        rows = connection.execute(
            sa.select(discovery_swept.c.song_id, discovery_swept.c.stamp).where(
                store.mine(discovery_swept)
            )
        ).all()
    return {int(row[0]): str(row[1]) for row in rows}


def _forget(store: EngineStore, song_ids: list[int]) -> None:
    for start in range(0, len(song_ids), 500):
        with store.write() as connection:
            connection.execute(
                sa.delete(discovery_swept).where(
                    store.mine(discovery_swept),
                    discovery_swept.c.song_id.in_(song_ids[start : start + 500]),
                )
            )


def _locked(connection: sa.Connection, store: EngineStore) -> None:
    """On PostgreSQL, one sweep write at a time per workspace, so two can't both decide to mark."""
    if connection.dialect.name == "postgresql":
        connection.execute(
            sa.text("SELECT pg_advisory_xact_lock(hashtext(:name))"),
            {"name": f"selecta.harmonic:{store.workspace_id}"},
        )


def record(
    store: EngineStore,
    song_id: int,
    stamp: str,
    links: Iterable[tuple[int, int, str, str, float]],
    compared_with: set[int],
) -> bool:
    """A song's new links and its mark, in one write. The mark is only written when every song
    marked now is one it was compared with (`compared_with`); otherwise the links stay and the
    song is compared again next time. Returns whether it was marked."""
    from selecta.engine_store import discovery

    with store.write() as connection:
        _locked(connection, store)
        discovery._insert_new(connection, store, links)
        marked = {
            int(row[0])
            for row in connection.execute(
                sa.select(discovery_swept.c.song_id).where(
                    store.mine(discovery_swept),
                    discovery_swept.c.song_id != song_id,
                    sa.not_(discovery_swept.c.stamp.startswith(UNREADABLE)),
                )
            )
        }
        if not marked <= compared_with:
            return False
        upsert(
            connection,
            discovery_swept,
            {"workspace_id": store.workspace_id, "song_id": song_id, "stamp": stamp},
            keys=["workspace_id", "song_id"],
        )
    return True


def _mark_unreadable(store: EngineStore, stamps: dict[int, str]) -> None:
    with store.write() as connection:
        for song_id, stamp in stamps.items():
            upsert(
                connection,
                discovery_swept,
                {"workspace_id": store.workspace_id, "song_id": song_id,
                 "stamp": UNREADABLE + stamp},
                keys=["workspace_id", "song_id"],
            )


class Sheets:
    """Songs' prepared chroma, by workspace, song and stamp, kept in this process up to
    `CACHE_SONGS`, so a sweep reads each song's arrays once rather than on every call."""

    def __init__(self, most: int = CACHE_SONGS) -> None:
        self.most = most
        self._kept: OrderedDict[tuple[str, int, str], Sheet | None] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, workspace_id: str, song_id: int, stamp: str) -> tuple[bool, Sheet | None]:
        key = (workspace_id, song_id, stamp)
        with self._lock:
            if key not in self._kept:
                return False, None
            self._kept.move_to_end(key)
            return True, self._kept[key]

    def put(self, workspace_id: str, song_id: int, stamp: str, sheet: Sheet | None) -> None:
        with self._lock:
            self._kept[(workspace_id, song_id, stamp)] = sheet
            self._kept.move_to_end((workspace_id, song_id, stamp))
            while len(self._kept) > self.most:
                self._kept.popitem(last=False)


SHEETS = Sheets()
_BUSY: dict[str, threading.Lock] = {}
_BUSY_LOCK = threading.Lock()


def _busy_lock(workspace_id: str) -> threading.Lock:
    with _BUSY_LOCK:
        return _BUSY.setdefault(workspace_id, threading.Lock())


def _load(
    store: EngineStore,
    artifacts: ArtifactStore,
    wanted: dict[int, str],
    sheets: Sheets,
) -> None:
    """Read these songs' arrays, a few in parallel, and keep each prepared (None: unreadable)."""
    from selecta.discovery.sweep_many import sheet
    from selecta.engine_store.songs import load_songs

    ids = sorted(wanted)
    chunks = [ids[start : start + 30] for start in range(0, len(ids), 30)]

    def read(chunk: list[int]) -> None:
        found, missing = load_songs(store, artifacts, chunk)
        for song in found:
            sheets.put(store.workspace_id, song.id, wanted[song.id], sheet(song))
        for song_id in missing:
            sheets.put(store.workspace_id, song_id, wanted[song_id], None)

    if len(chunks) == 1:
        read(chunks[0])
        return
    with ThreadPoolExecutor(max_workers=min(READERS, len(chunks))) as pool:
        list(pool.map(read, chunks))


def catch_up(
    store: EngineStore,
    artifacts: ArtifactStore,
    *,
    budget_s: float = BUDGET_S,
    most_loads: int = MOST_LOADS,
    sheets: Sheets = SHEETS,
    clock: Callable[[], float] = time.monotonic,
) -> dict[str, Any]:
    """Compare songs not swept yet with every swept song until `budget_s` is spent; returns
    `progress` with how many were compared now. Another call already running for this
    workspace in this process answers `busy` at once."""
    from selecta.discovery.sweep_many import links_against
    from selecta.engine_store import discovery

    began = clock()
    lock = _busy_lock(store.workspace_id)
    if not lock.acquire(blocking=False):
        return {**progress(store), "busy": True, "swept_now": 0}
    swept_now = 0
    try:
        stamps = ready(store)
        marks = swept(store)
        stale = [song_id for song_id, mark in marks.items()
                 if stamps.get(song_id) not in (mark, mark.removeprefix(UNREADABLE))]
        if stale:
            _forget(store, stale)
        done = sorted(song_id for song_id, mark in marks.items() if stamps.get(song_id) == mark)
        unreadable = {
            song_id for song_id, mark in marks.items()
            if mark.startswith(UNREADABLE) and stamps.get(song_id) == mark[len(UNREADABLE):]
        }
        pending = sorted(set(stamps) - set(done) - unreadable)
        if not pending:
            return {**progress(store), "swept_now": 0}
        # every swept song's chroma first, then the next songs to compare, within the loads
        wanted: dict[int, str] = {}
        for song_id in [*done, *pending]:
            if len(wanted) >= most_loads:
                break
            if not sheets.get(store.workspace_id, song_id, stamps[song_id])[0]:
                wanted[song_id] = stamps[song_id]
        if wanted:
            _load(store, artifacts, wanted, sheets)
        known = {song_id: sheets.get(store.workspace_id, song_id, stamps[song_id])
                 for song_id in [*done, *pending]}
        if any(not known[song_id][0] for song_id in done):
            return {**progress(store), "swept_now": 0}
        others = [known[song_id][1] for song_id in done if known[song_id][1] is not None]
        compared = set(done)
        lost: dict[int, str] = {}
        for song_id in pending:
            if clock() - began > budget_s:
                break
            held, one = known[song_id]
            if not held:
                break
            if one is None:
                lost[song_id] = stamps[song_id]
                continue
            found = [
                link
                for _, _, pair in links_against(one, others, cousins=False)
                for link in pair
            ]
            found.sort(key=lambda link: -link[4])
            links = [discovery.link(*link) for link in found[:MOST_PER_SONG]]
            if record(store, song_id, stamps[song_id], links, compared):
                swept_now += 1
                compared.add(song_id)
                others.append(one)
            else:
                break
        if lost:
            _mark_unreadable(store, lost)
        return {**progress(store), "swept_now": swept_now}
    finally:
        lock.release()


def progress(store: EngineStore) -> dict[str, Any]:
    """How far the account's sweep has got, and what is still on its way:

    - `songs`: songs that can be compared; `swept`: compared with every other so far;
      `unreadable`: measured, but their arrays can't be read;
    - `measuring`: songs in the cloud library the cloud studio hasn't measured yet;
    - `unmeasured`: other songs with no facts yet (kept only on devices);
    - `found`: harmonic matches found so far, `waiting` of them not answered yet."""
    from selecta.local_media.store import cloud_copies

    stamps = ready(store)
    marks = swept(store)
    swept_count = sum(1 for song_id, mark in marks.items() if stamps.get(song_id) == mark)
    unreadable = sum(
        1 for song_id, mark in marks.items()
        if mark.startswith(UNREADABLE) and stamps.get(song_id) == mark[len(UNREADABLE):]
    )
    with store.read() as connection:
        measured = sa.select(analysis.c.song_id).where(store.mine(analysis))
        aside = sa.select(song_overrides.c.song_id).where(
            store.mine(song_overrides), song_overrides.c.is_music.is_(False)
        )
        without = [
            int(song_id)
            for song_id in connection.execute(
                sa.select(local_songs.c.id).where(
                    store.mine(local_songs),
                    local_songs.c.deleted_at.is_(None),
                    local_songs.c.duplicate_of.is_(None),
                    local_songs.c.id.not_in(measured),
                    local_songs.c.id.not_in(aside),
                )
            ).scalars()
        ]
        in_cloud = len(cloud_copies(connection, store.workspace_id, without)) if without else 0
        counts = connection.execute(
            sa.select(seam_book.c.status, sa.func.count())
            .where(store.mine(seam_book), seam_book.c.kind == "harmonic_sequence_candidate")
            .group_by(seam_book.c.status)
        ).all()
    found = {str(status): int(count) for status, count in counts}
    return {
        "songs": len(stamps),
        "swept": swept_count,
        "unreadable": unreadable,
        "measuring": in_cloud,
        "unmeasured": len(without) - in_cloud,
        "found": sum(found.values()),
        "waiting": found.get("new", 0),
    }


__all__ = [
    "BUDGET_S",
    "CACHE_SONGS",
    "MOST_LOADS",
    "MOST_PER_SONG",
    "SHEETS",
    "Sheets",
    "catch_up",
    "progress",
    "ready",
    "record",
    "stamp_of",
    "swept",
]
