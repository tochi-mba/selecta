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
`MOST_PER_SONG` for each song swept (those that play best: as recorded first, then the smallest
key move and the closest tempo, `sweep_many.best_links`), so a library of songs on the same four
chords can't fill the account with links nobody can hear: the Desktop also finds tonal-profile
cousins, which nothing reads, and keeps every sequence. Every sweep suggests only the key moves
`chord_index.vocal_safe_shift` allows. Past `INDEX_FROM` songs, a song is scored only against the
partners a chord-delta index retrieves for it (`_catch_up_indexed`). numpy and the database only:
no audio library.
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

from selecta.discovery.chord_index import ChordIndex, IndexedSong, extract_buckets
from selecta.engine_store import EngineStore, upsert
from selecta.engine_store.chord_index_schema import song_chord_signatures
from selecta.engine_store.schema import analysis, discovery_swept, seam_book, song_overrides
from selecta.local_media.schema import local_songs
from selecta.local_media.versions import listed_songs
from selecta.storage.artifacts import ArtifactStore

VERSION = 3
"""Part of every stamp: changing how songs are compared marks every song for comparing again.
2: only the key moves `chord_index.vocal_safe_shift` allows, the best-playing links kept first.
3: the chord index's signatures gained 3-step shingles (`chord_index.SHORT_STEPS`)."""
INDEX_FROM = 300
"""Past this many ready songs a song is scored only against the partners the chord-delta index
retrieves for it (`_catch_up_indexed`), not every swept song. Measured with
tools/harmonic_index_recall.py on made-up libraries (the owner's Desktop library had no analysed
songs to measure): the index kept 100%, 97% and 96% of the pairs a member would say yes to and
100%, 94% and 100% of the full sweep's 50 best links at 300, 700 and 1,000 songs, against targets
of 90% and 80%, in 74%, 49% and 27% of the full sweep's time (48.8, 114.3 and 337.7 ms a song
for the full sweep). Rebuilding the index from stored signatures takes about 0.14 s a call at
2,150 songs. Below 300 the full sweep costs under 50 ms a song and finds everything."""
PARTNERS = 250
"""The most partners the index retrieves for one song."""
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
    # the songs a person sees (`listed_songs`: live, one row per song), measured and kept as music
    return (
        listed_songs(
            store.workspace_id,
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


def _save_signatures(
    store: EngineStore,
    entries: list[tuple[int, str, Sheet | None]],
) -> None:
    """Persist compact chord-delta signatures so large libraries never thrash `SHEETS`."""
    if not entries:
        return
    now = time.time()
    with store.write() as connection:
        for song_id, stamp, built in entries:
            buckets = extract_buckets(built.chroma, built.starts) if built is not None else ()
            upsert(
                connection,
                song_chord_signatures,
                {
                    "workspace_id": store.workspace_id,
                    "song_id": int(song_id),
                    "stamp": stamp,
                    "bpm": built.bpm if built is not None else None,
                    "beats_per_bar": built.beats_per_bar if built is not None else None,
                    "bar_count": int(len(built.bar_times)) if built is not None else 0,
                    "buckets": json.dumps(list(buckets)),
                    "updated_at": now,
                },
                keys=["workspace_id", "song_id"],
            )


def _load_chord_index(
    store: EngineStore,
    stamps: dict[int, str],
    artists: dict[int, str],
) -> tuple[ChordIndex, set[int]]:
    """Build an in-memory `ChordIndex` from persisted SQL signatures."""
    index = ChordIndex()
    present: set[int] = set()
    with store.read() as connection:
        rows = connection.execute(
            sa.select(
                song_chord_signatures.c.song_id,
                song_chord_signatures.c.stamp,
                song_chord_signatures.c.bpm,
                song_chord_signatures.c.beats_per_bar,
                song_chord_signatures.c.buckets,
            ).where(store.mine(song_chord_signatures))
        ).all()
    for song_id, stamp, bpm, beats_per_bar, buckets_json in rows:
        sid = int(song_id)
        if stamps.get(sid) != stamp:
            continue
        present.add(sid)
        try:
            buckets = tuple(str(b) for b in json.loads(buckets_json or "[]"))
        except (TypeError, ValueError):
            buckets = ()
        index.add(
            IndexedSong(
                song_id=sid,
                artist=artists.get(sid, ""),
                bpm=float(bpm) if bpm is not None else None,
                beats_per_bar=int(beats_per_bar or 4),
                buckets=buckets,
            )
        )
    return index, present


def _artists(store: EngineStore) -> dict[int, str]:
    from selecta.lyrics.lrclib import clean_artist

    with store.read() as connection:
        rows = connection.execute(
            listed_songs(store.workspace_id, local_songs.c.id, local_songs.c.artist)
        ).all()
    return {int(row[0]): clean_artist(row[1]).casefold() for row in rows}


def _load(
    store: EngineStore,
    artifacts: ArtifactStore,
    wanted: dict[int, str],
    sheets: Sheets,
) -> list[tuple[int, str, Sheet | None]]:
    """Read these songs' arrays, a few in parallel, and keep each prepared (None: unreadable)."""
    from selecta.discovery.sweep_many import sheet
    from selecta.engine_store.songs import load_songs

    ids = sorted(wanted)
    chunks = [ids[start : start + 30] for start in range(0, len(ids), 30)]
    loaded: list[tuple[int, str, Sheet | None]] = []
    lock = threading.Lock()

    def read(chunk: list[int]) -> None:
        found, missing = load_songs(store, artifacts, chunk)
        batch: list[tuple[int, str, Sheet | None]] = []
        for song in found:
            built = sheet(song)
            sheets.put(store.workspace_id, song.id, wanted[song.id], built)
            batch.append((song.id, wanted[song.id], built))
        for song_id in missing:
            sheets.put(store.workspace_id, song_id, wanted[song_id], None)
            batch.append((song_id, wanted[song_id], None))
        with lock:
            loaded.extend(batch)

    if len(chunks) == 1:
        read(chunks[0])
    else:
        with ThreadPoolExecutor(max_workers=min(READERS, len(chunks))) as pool:
            list(pool.map(read, chunks))
    _save_signatures(store, loaded)
    return loaded


def _catch_up_indexed(
    store: EngineStore,
    artifacts: ArtifactStore,
    *,
    stamps: dict[int, str],
    done: list[int],
    pending: list[int],
    budget_s: float,
    most_loads: int,
    sheets: Sheets,
    clock: Callable[[], float],
    began: float,
) -> int:
    """The sweep for a library past `INDEX_FROM` ready songs (or past what `sheets` holds).

    Persists missing signatures in batches, retrieves only tempo-compatible chord-delta candidate
    partners per pending song (at most `PARTNERS`, and below `sheets.most`), and keeps the links
    that play best (`sweep_many.best_links`), so a large library sweeps in bounded RAM.
    """
    from selecta.discovery.sweep_many import best_links
    from selecta.engine_store import discovery

    artists = _artists(store)
    index, present = _load_chord_index(store, stamps, artists)
    missing_done = [sid for sid in done if sid not in present]
    if missing_done:
        batch = {sid: stamps[sid] for sid in missing_done[:most_loads]}
        _load(store, artifacts, batch, sheets)
        if len(missing_done) > len(batch):
            return 0
        index, _ = _load_chord_index(store, stamps, artists)

    compared = set(done)
    lost: dict[int, str] = {}
    swept_now = 0
    max_partners = max(1, min(PARTNERS, sheets.most - 1))

    for song_id in pending:
        if clock() - began > budget_s:
            break
        held, one = sheets.get(store.workspace_id, song_id, stamps[song_id])
        if not held:
            _load(store, artifacts, {song_id: stamps[song_id]}, sheets)
            held, one = sheets.get(store.workspace_id, song_id, stamps[song_id])
        if not held or one is None:
            lost[song_id] = stamps[song_id]
            continue
        buckets = extract_buckets(one.chroma, one.starts)
        partner_ids = index.candidates(
            song_id,
            one.artist,
            one.bpm,
            buckets,
            allowed_ids=compared,
            max_candidates=max_partners,
        )
        missing_partners = {
            pid: stamps[pid]
            for pid in partner_ids
            if not sheets.get(store.workspace_id, pid, stamps[pid])[0]
        }
        if missing_partners:
            _load(store, artifacts, missing_partners, sheets)
        others = []
        for pid in partner_ids:
            ok, partner = sheets.get(store.workspace_id, pid, stamps[pid])
            if ok and partner is not None:
                others.append(partner)
        links = [discovery.link(*link) for link in best_links(one, others, MOST_PER_SONG)]
        if record(store, song_id, stamps[song_id], links, compared):
            swept_now += 1
            compared.add(song_id)
            index.add(
                IndexedSong(
                    song_id=one.id,
                    artist=one.artist,
                    bpm=one.bpm,
                    beats_per_bar=one.beats_per_bar,
                    buckets=buckets,
                )
            )
        else:
            break
    if lost:
        _mark_unreadable(store, lost)
    return swept_now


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
    from selecta.discovery.sweep_many import best_links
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
        # a large library, or more songs than `sheets` holds (which would evict the swept songs'
        # sheets mid-call): each song is scored against the chord index's partners for it
        if len(done) + len(pending) > min(INDEX_FROM, sheets.most):
            swept_now = _catch_up_indexed(
                store,
                artifacts,
                stamps=stamps,
                done=done,
                pending=pending,
                budget_s=budget_s,
                most_loads=most_loads,
                sheets=sheets,
                clock=clock,
                began=began,
            )
            return {**progress(store), "swept_now": swept_now}
        # Every swept song's chroma fits in `sheets`: load missing swept songs first, then pending.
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
            links = [discovery.link(*link) for link in best_links(one, others, MOST_PER_SONG)]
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


STUDIO_GAVE_UP = ("failed", "quarantined", "cancelled")
"""Job states after which the cloud studio measures a song only when asked to try again
(`hosted_status.customer_status` says failed)."""


def _not_measured(connection: Any, workspace_id: str, asset_ids: list[str]) -> tuple[int, int]:
    """Of these cloud library uploads, how many the cloud studio could not measure: its analysis
    ended without a result, or the song is too long for it. One read per thousand uploads."""
    if not asset_ids:
        return 0, 0
    from selecta import hosted_limits
    from selecta.hosted_render import ANALYSE, analysis_hash
    from selecta.storage.schema import assets
    from selecta.work.schema import artifacts, jobs

    digests: dict[str, str] = {}
    long: set[str] = set()
    for start in range(0, len(asset_ids), 1000):
        for row in connection.execute(
            sa.select(assets.c.id, assets.c.sha256, assets.c.duration_s).where(
                assets.c.workspace_id == workspace_id,
                assets.c.id.in_(asset_ids[start : start + 1000]),
            )
        ):
            digests[str(row.id)] = analysis_hash(row.sha256)
            if hosted_limits.too_long(row.duration_s):
                long.add(str(row.id))
    hashes = sorted(set(digests.values()))
    made: set[str] = set()
    latest: dict[str, str] = {}
    for start in range(0, len(hashes), 1000):
        part = hashes[start : start + 1000]
        made.update(
            connection.execute(
                sa.select(artifacts.c.input_hash).where(
                    artifacts.c.workspace_id == workspace_id,
                    artifacts.c.kind == "analysis",
                    artifacts.c.input_hash.in_(part),
                )
            ).scalars()
        )
        for row in connection.execute(
            sa.select(jobs.c.idempotency_key, jobs.c.state)
            .where(
                jobs.c.workspace_id == workspace_id,
                jobs.c.type == ANALYSE,
                jobs.c.idempotency_key.in_(part),
            )
            .order_by(jobs.c.created_at.desc(), jobs.c.id.desc())
        ):
            latest.setdefault(str(row.idempotency_key), str(row.state))
    # a result already made is on its way into the song's facts: still measuring, as before
    waiting = {asset: digest for asset, digest in digests.items() if digest not in made}
    too_long = sum(1 for asset in waiting if asset in long)
    failed = sum(
        1
        for asset, digest in waiting.items()
        if asset not in long and latest.get(digest) in STUDIO_GAVE_UP
    )
    return failed, too_long


def progress(store: EngineStore) -> dict[str, Any]:
    """How far the account's sweep has got, and what is still on its way:

    - `songs`: songs that can be compared; `swept`: compared with every other so far;
      `unreadable`: measured, but their arrays can't be read;
    - `measuring`: songs in the cloud library the cloud studio hasn't measured yet;
    - `failed`: of those, songs whose measuring ended without a result (failed, quarantined or
      cancelled, which Uploads offers to try again), so they no longer count as `measuring`;
    - `too_long`: of those, songs longer than the cloud studio measures (`hosted_limits`);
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
        copies = cloud_copies(connection, store.workspace_id, without) if without else {}
        failed, too_long = _not_measured(
            connection, store.workspace_id, [entry["asset_id"] for entry in copies.values()]
        )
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
        "measuring": len(copies) - failed - too_long,
        "failed": failed,
        "too_long": too_long,
        "unmeasured": len(without) - len(copies),
        "found": sum(found.values()),
        "waiting": found.get("new", 0),
    }


__all__ = [
    "BUDGET_S",
    "CACHE_SONGS",
    "INDEX_FROM",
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
