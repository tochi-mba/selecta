"""SQLite storage for the library and its analysis summaries.

Heavy per-song arrays live in npz files under the features directory, so this database stays
small enough to query freely.
"""

from __future__ import annotations

import json
import os
import sqlite3
import threading
from pathlib import Path
from typing import Any

from selecta import flags, local_upgrade
from selecta.engine_store import library_rows

SCHEMA = """
CREATE TABLE IF NOT EXISTS songs (
    id INTEGER PRIMARY KEY,
    path TEXT NOT NULL UNIQUE,
    folder TEXT NOT NULL,
    size INTEGER NOT NULL,
    mtime REAL NOT NULL,
    duration REAL NOT NULL,
    artist TEXT,
    title TEXT,
    album TEXT,
    genre TEXT,
    year TEXT,
    bitrate INTEGER,
    sample_rate INTEGER,
    lossless INTEGER NOT NULL DEFAULT 0,
    is_music INTEGER NOT NULL DEFAULT 1,
    set_aside_reason TEXT,
    music_override INTEGER,
    duplicate_of INTEGER REFERENCES songs(id)
    ,processing_priority INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS songs_is_music ON songs(is_music);
-- SF-0235-05: Library pages walk these in sort order and stop after one page, and counts read
-- songs_listed alone, so a 20,000-song library pages without sorting every song each time.
CREATE INDEX IF NOT EXISTS songs_title_order ON songs(lower(coalesce(title,'')), id);
CREATE INDEX IF NOT EXISTS songs_artist_order ON songs(lower(coalesce(artist,'')), id);
CREATE INDEX IF NOT EXISTS songs_listed ON songs(is_music, duplicate_of);

CREATE TABLE IF NOT EXISTS analysis (
    song_id INTEGER PRIMARY KEY REFERENCES songs(id) ON DELETE CASCADE,
    version INTEGER NOT NULL,
    bpm REAL,
    constant_tempo INTEGER,
    grid_confidence REAL,
    beats_per_bar INTEGER,
    key TEXT,
    camelot TEXT,
    key_confidence REAL,
    key_agrees_chroma INTEGER,
    lufs REAL,
    peak_db REAL,
    energy REAL,
    sections TEXT,
    timbre TEXT,
    timings TEXT,
    error TEXT,
    analysed_at TEXT DEFAULT CURRENT_TIMESTAMP
);
-- r8d: status polls count current analyses and the library asks for the newest version. Rows
-- carry sections and timbre, so counting them without this reads every page of the table.
CREATE INDEX IF NOT EXISTS analysis_version ON analysis(version, error);

CREATE TABLE IF NOT EXISTS lyrics (
    song_id INTEGER PRIMARY KEY REFERENCES songs(id) ON DELETE CASCADE,
    status TEXT NOT NULL,
    synced TEXT,
    plain TEXT,
    fetched_at TEXT DEFAULT CURRENT_TIMESTAMP
);
-- r8d: status polls count synced lyrics; without this each count reads every lyric's text.
CREATE INDEX IF NOT EXISTS lyrics_status ON lyrics(status);

CREATE TABLE IF NOT EXISTS song_overrides (
    song_id INTEGER PRIMARY KEY REFERENCES songs(id) ON DELETE CASCADE,
    bpm REAL,
    camelot TEXT,
    updated_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS preferences (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS seam_book (
    id INTEGER PRIMARY KEY,
    song_a INTEGER NOT NULL REFERENCES songs(id) ON DELETE CASCADE,
    song_b INTEGER NOT NULL REFERENCES songs(id) ON DELETE CASCADE,
    kind TEXT NOT NULL,
    payload TEXT NOT NULL,
    score REAL NOT NULL,
    status TEXT NOT NULL DEFAULT 'new',
    UNIQUE(song_a, song_b, kind, payload)
);
-- r8d: Discover reads one kind best first, and every connect looks for legacy kinds, so neither
-- walks every word link. Removing a song finds its links as song_b without a full scan too.
CREATE INDEX IF NOT EXISTS seam_book_kind ON seam_book(kind, score DESC, id);
CREATE INDEX IF NOT EXISTS seam_book_song_b ON seam_book(song_b);

CREATE TABLE IF NOT EXISTS ratings (
    id INTEGER PRIMARY KEY,
    seam_id INTEGER REFERENCES seam_book(id) ON DELETE SET NULL,
    song_a INTEGER NOT NULL REFERENCES songs(id),
    song_b INTEGER NOT NULL REFERENCES songs(id),
    method TEXT NOT NULL,
    rating INTEGER NOT NULL CHECK(rating BETWEEN 1 AND 5),
    tags TEXT NOT NULL DEFAULT '[]',
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
-- r8d: the foreign keys' own lookups. Without these, removing one song or one link scans every
-- rating (SQLite doesn't index a foreign key by itself), and a relink counts them the same way.
CREATE INDEX IF NOT EXISTS ratings_seam ON ratings(seam_id);
CREATE INDEX IF NOT EXISTS ratings_song_a ON ratings(song_a);
CREATE INDEX IF NOT EXISTS ratings_song_b ON ratings(song_b);

CREATE TABLE IF NOT EXISTS drafts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    items TEXT NOT NULL DEFAULT '[]',
    history TEXT NOT NULL DEFAULT '[]',
    ready_only INTEGER NOT NULL DEFAULT 0,
    line INTEGER,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT DEFAULT CURRENT_TIMESTAMP
);
-- My Mixes lists drafts in this order (mix.LISTED_ORDER) without sorting them, and the render line
-- (and clearing it) reads only the few drafts in line, never every draft with its revisions.
CREATE INDEX IF NOT EXISTS drafts_listed
    ON drafts(line IS NULL, line, updated_at DESC, id DESC);
CREATE INDEX IF NOT EXISTS drafts_in_line ON drafts(line, id) WHERE line IS NOT NULL;

CREATE TABLE IF NOT EXISTS queue (
    position INTEGER PRIMARY KEY,
    song_id INTEGER NOT NULL REFERENCES songs(id),
    state TEXT NOT NULL DEFAULT 'planned',
    transition TEXT,
    reason TEXT,
    locked INTEGER NOT NULL DEFAULT 0,
    seam TEXT
);
"""


def escaped(text: str) -> str:
    """Text for LIKE ... ESCAPE, so that a % or _ in it means itself."""
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def containing(text: str) -> str:
    """The pattern for finding this text anywhere in a column, with LIKE ? ESCAPE."""
    return f"%{escaped(text)}%"


# Takes two containing(text) parameters. A song with no tags can still be found.
SEARCHING_NAMES = (
    "(coalesce(s.artist,'') LIKE ? ESCAPE '\\' OR coalesce(s.title,'') LIKE ? ESCAPE '\\')"
)


def _saved_mixes_become_drafts(conn: sqlite3.Connection) -> None:
    """Saved mixes were kept as one preference. They're drafts now, and none is lost or doubled,
    even if the page's first two requests both get here."""
    row = conn.execute("SELECT value FROM preferences WHERE key='saved_mixes'").fetchone()
    if row is None:
        return
    for saved in reversed(json.loads(row["value"]) or []):
        items = json.dumps(saved.get("items") or [])
        known = conn.execute(
            "SELECT 1 FROM drafts WHERE name=? AND items=?", (saved["name"], items)
        ).fetchone()
        if known is None:
            conn.execute("INSERT INTO drafts(name,items) VALUES(?,?)", (saved["name"], items))
    conn.execute("DELETE FROM preferences WHERE key='saved_mixes'")
    conn.commit()


# r8d: every request opens the library. The schema script and the column checks run once per
# process for each library file; after that a connect only takes the data steps below, which use
# indexes and normally find nothing. SQLite's schema cookie changes whenever the file's schema does
# (a dropped table, a column another process added), and a restored or replaced file is a different
# file, so either brings the full check back.
_CHECKED: dict[tuple[str, int, int], int] = {}
_checked_lock = threading.Lock()
JOURNAL_SIZE_LIMIT = 64 * 1024 * 1024


class LibraryConnection(sqlite3.Connection):
    """A library connection `connect` opened. It keeps the file it reads and, once it is at the
    engine chain's head, the file's engine stamp (`engine_store.library.path_of` and
    `stamp_of`), so a store call does not ask the file again for either: one ask per
    connection, where every store call asked twice (T-20261126-3582). A plain `sqlite3`
    connection keeps nothing and is asked each time."""

    library_path: Path | None = None
    engine_stamp: str | None = None


def _identity(path: Path | str) -> tuple[str, int, int] | None:
    """This exact file. Anything that can't be told apart from another gets the full check."""
    try:
        facts = os.stat(path)
    except (OSError, ValueError):
        return None
    if not facts.st_ino:
        return None
    return (os.path.normcase(os.path.abspath(path)), facts.st_dev, facts.st_ino)


def _schema_cookie(conn: sqlite3.Connection) -> int:
    return int(conn.execute("PRAGMA schema_version").fetchone()[0])


def _already_checked(conn: sqlite3.Connection, identity: tuple[str, int, int] | None) -> bool:
    if identity is None:
        return False
    with _checked_lock:
        cookie = _CHECKED.get(identity)
    return (
        cookie is not None
        and cookie == _schema_cookie(conn)
        and not local_upgrade.upgrade_needed(conn)
    )


def _legacy_kinds_renamed(conn: sqlite3.Connection) -> None:
    legacy = conn.execute(
        "SELECT id,kind,payload FROM seam_book WHERE kind IN ('same_melody','harmonic_cousin')"
    ).fetchall()
    for row in legacy:
        payload = {
            "method": "legacy_whole_track_mean_chroma",
            "legacy_kind": row["kind"],
            "legacy_payload": row["payload"],
            "reason": (
                "Average pitch-profile resemblance; melody and chord order were not verified."
            ),
        }
        conn.execute(
            "UPDATE seam_book SET kind='tonal_profile_cousin',payload=? WHERE id=?",
            (json.dumps(payload), row["id"]),
        )
    if legacy:
        conn.commit()


def connect(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(path, factory=LibraryConnection)
    conn.library_path = Path(os.path.abspath(path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA cache_size=-64000")
    conn.execute("PRAGMA temp_store=MEMORY")
    conn.execute("PRAGMA mmap_size=268435456")
    conn.execute("PRAGMA busy_timeout=10000")
    conn.execute("PRAGMA foreign_keys=ON")
    # r8d: not kept in the file, so every connection sets it; a long render can't grow the WAL
    # without bound between checkpoints
    conn.execute(f"PRAGMA journal_size_limit={JOURNAL_SIZE_LIMIT}")
    identity = _identity(path)
    if _already_checked(conn, identity):
        _saved_mixes_become_drafts(conn)
        _legacy_kinds_renamed(conn)
        return conn
    # an older library is copied aside before any step below changes it (core.upgrade_backup)
    local_upgrade.backup_before_migrating(conn, path)
    conn.executescript(SCHEMA)
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(songs)")}
    if "processing_priority" not in columns:
        conn.execute("ALTER TABLE songs ADD COLUMN processing_priority INTEGER NOT NULL DEFAULT 0")
        conn.commit()
    if "seam" not in {row["name"] for row in conn.execute("PRAGMA table_info(queue)")}:
        try:
            conn.execute("ALTER TABLE queue ADD COLUMN seam TEXT")
            conn.commit()
        except sqlite3.OperationalError as problem:
            # the page opens with two requests at once, and the other one may have just added it
            if "duplicate column" not in str(problem):
                raise
    if "ready_only" not in {row["name"] for row in conn.execute("PRAGMA table_info(drafts)")}:
        try:
            conn.execute("ALTER TABLE drafts ADD COLUMN ready_only INTEGER NOT NULL DEFAULT 0")
            conn.commit()
        except sqlite3.OperationalError as problem:
            if "duplicate column" not in str(problem):
                raise
    _saved_mixes_become_drafts(conn)
    _legacy_kinds_renamed(conn)
    local_upgrade.mark_migrated(conn)
    if flags.on("core.engine_store"):
        # the engine tables' own migrations, stamped and run only now, after the backup above
        from selecta.engine_store import library

        library.bring_forward(path)
    identity = identity or _identity(path)  # a new file exists only once it has been opened
    if identity is not None:
        with _checked_lock:
            _CHECKED[identity] = _schema_cookie(conn)
    return conn


def upsert_song(conn: sqlite3.Connection, song: dict[str, Any]) -> None:
    columns = list(song)
    placeholders = ", ".join(f":{c}" for c in columns)
    updates = ", ".join(f"{c}=excluded.{c}" for c in columns if c != "path")
    named = _song_columns(conn) if {"size", "mtime"} <= set(song) else set()
    hashed = named & {"content_hash", "audio_id"}
    if "audio_id" in hashed - set(song) and "audio_id_was" in named - set(song):
        # the audio id the changed file had, kept for the hash job to compare (lib0013audiowas);
        # assigned before audio_id below, and SQLite reads every value from the row as it was
        updates += (
            ", audio_id_was=CASE WHEN songs.size IS NOT excluded.size "
            "OR songs.mtime IS NOT excluded.mtime "
            "THEN coalesce(nullif(songs.audio_id, ''), songs.audio_id_was) "
            "ELSE songs.audio_id_was END"
        )
    for column in sorted(hashed - set(song)):
        # a file that changed is other bytes, so the hash it had (core.engine_store) goes; the
        # hash job or the next analysis fills it again. Kept even with the flag off, so a hash
        # never outlives its file whichever way the flag was when the file changed. The audio id
        # (library.audio_identity) goes too: the job reads it again, and a tag edit gives back
        # the same one, so the song's features are found under the same key.
        updates += (
            f", {column}=CASE WHEN songs.size IS NOT excluded.size "
            f"OR songs.mtime IS NOT excluded.mtime THEN NULL ELSE songs.{column} END"
        )
    conn.execute(
        f"INSERT INTO songs ({', '.join(columns)}) VALUES ({placeholders}) "
        f"ON CONFLICT(path) DO UPDATE SET {updates}",
        song,
    )


def _song_columns(conn: sqlite3.Connection) -> set[str]:
    return {row[1] for row in conn.execute("PRAGMA table_info(songs)")}


def _hashes_songs(conn: sqlite3.Connection) -> bool:
    """Whether this library has `songs.content_hash`, added by the engine store's migration."""
    return "content_hash" in _hash_columns(conn)


def _hash_columns(conn: sqlite3.Connection) -> set[str]:
    """Which of the engine store's per-file hashes this library has (`lib0003songs`,
    `lib0004audioid`): each describes the bytes, so each goes when the file changes."""
    names = {row[1] for row in conn.execute("PRAGMA table_info(songs)")}
    return names & {"content_hash", "audio_id"}


def known_files(conn: sqlite3.Connection) -> dict[str, tuple[int, float]]:
    with library_rows.reading(conn) as source:
        rows = source.execute("SELECT path, size, mtime FROM songs")
        return {row["path"]: (row["size"], row["mtime"]) for row in rows}


def save_analysis(conn: sqlite3.Connection, song_id: int, values: dict[str, Any]) -> None:
    store = library_rows.store_path(conn)
    if store is not None:
        from selecta.engine_store import library_writes

        library_writes.save_analysis(store, song_id, values)
        return
    record = dict(values, song_id=song_id)
    for key in ("sections", "timbre", "timings"):
        if key in record and not isinstance(record[key], str | type(None)):
            record[key] = json.dumps(record[key])
    columns = list(record)
    placeholders = ", ".join(f":{c}" for c in columns)
    updates = ", ".join(f"{c}=excluded.{c}" for c in columns if c != "song_id")
    conn.execute(
        f"INSERT INTO analysis ({', '.join(columns)}) VALUES ({placeholders}) "
        f"ON CONFLICT(song_id) DO UPDATE SET {updates}",
        record,
    )
    conn.commit()


def save_lyrics(
    conn: sqlite3.Connection, song_id: int, status: str, synced: str | None, plain: str | None
) -> None:
    store = library_rows.store_path(conn)
    if store is not None:
        from selecta.engine_store import library_writes

        library_writes.save_lyrics(store, song_id, status, synced, plain)
        return
    conn.execute(
        "INSERT INTO lyrics (song_id, status, synced, plain) VALUES (?, ?, ?, ?) "
        "ON CONFLICT(song_id) DO UPDATE SET status=excluded.status, synced=excluded.synced, "
        "plain=excluded.plain, fetched_at=CURRENT_TIMESTAMP",
        (song_id, status, synced, plain),
    )
    conn.commit()


def songs_needing_analysis(
    conn: sqlite3.Connection,
    version: int,
    folder_contains: str | None = None,
    only_existing: bool = False,
) -> list[sqlite3.Row]:
    query = (
        "SELECT s.* FROM songs s LEFT JOIN analysis a ON a.song_id = s.id "
        "WHERE s.is_music = 1 AND s.duplicate_of IS NULL "
        "AND (a.song_id IS NULL OR a.version < ?)"
    )
    if only_existing:
        query += " AND a.song_id IS NOT NULL"
    params: list[Any] = [version]
    if folder_contains:
        query += " AND s.folder LIKE ?"
        params.append(f"%{folder_contains}%")
    with library_rows.reading(conn) as source:
        return source.execute(
            query + " ORDER BY s.processing_priority DESC, s.id", params
        ).fetchall()


def anything_to_analyse(conn: sqlite3.Connection, version: int) -> bool:
    """Whether `songs_needing_analysis` would find a song, without listing them all."""
    query = (
        "SELECT 1 FROM songs s LEFT JOIN analysis a ON a.song_id = s.id "
        "WHERE s.is_music = 1 AND s.duplicate_of IS NULL "
        "AND (a.song_id IS NULL OR a.version < ?) LIMIT 1"
    )
    with library_rows.reading(conn) as source:
        return source.execute(query, (version,)).fetchone() is not None


def songs_analysed(conn: sqlite3.Connection, version: int) -> list[sqlite3.Row]:
    """The library's songs analysed at `version` or later without an error, in the order the
    library analyses them (`songs_needing_analysis`)."""
    query = (
        "SELECT s.* FROM songs s JOIN analysis a ON a.song_id = s.id "
        "WHERE s.is_music = 1 AND s.duplicate_of IS NULL AND a.version >= ? "
        "AND a.error IS NULL ORDER BY s.processing_priority DESC, s.id"
    )
    with library_rows.reading(conn) as source:
        return source.execute(query, (version,)).fetchall()


def is_analysed(conn: sqlite3.Connection, song_id: int, version: int) -> bool:
    with library_rows.reading(conn) as source:
        found = source.execute(
            "SELECT 1 FROM analysis WHERE song_id=? AND version>=? AND error IS NULL",
            (song_id, version),
        ).fetchone()
    return found is not None


def song_by_id(conn: sqlite3.Connection, song_id: int) -> sqlite3.Row | None:
    with library_rows.reading(conn) as source:
        return source.execute("SELECT * FROM songs WHERE id = ?", (song_id,)).fetchone()


def preference(conn: sqlite3.Connection, key: str, default: Any = None) -> Any:
    store = library_rows.store_path(conn)
    if store is not None:
        from selecta.engine_store import library_writes

        return library_writes.preference(store, key, default)
    row = conn.execute("SELECT value FROM preferences WHERE key = ?", (key,)).fetchone()
    return json.loads(row["value"]) if row else default


def set_preference(conn: sqlite3.Connection, key: str, value: Any) -> None:
    store = library_rows.store_path(conn)
    if store is not None:
        from selecta.engine_store import library_writes

        library_writes.set_preference(store, key, value)
        return
    conn.execute(
        "INSERT INTO preferences(key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=CURRENT_TIMESTAMP",
        (key, json.dumps(value)),
    )
    conn.commit()
