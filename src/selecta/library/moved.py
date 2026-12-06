"""Songs whose file moved: a new path whose audio id matches exactly one song whose file has gone
takes that song's row, so its analysis, corrections and ratings follow it
(`library.moved_files`, T-20261125-48ce).

A scan that finds new files and misses others reads each new file that could be one of the missing
songs (the same kind of file, about as long) once, for its audio id and file hash
(docs/engineering/audio-identity.md). Most scans miss nothing and read nothing extra. A row is
re-pointed only when every one of these holds:

- the row has an audio id, and the new file's is the same one (never "");
- no other row in the library has that audio id: with two copies of a song, which one moved?
- no other new file has it either: one song can't move to two places;
- the row is one this scan is about to forget, its file inside the folder being read and not
  listed, with the scan not holding missing songs back as a drive that's away. A song of another
  folder is in use there and is left alone;
- the old file really isn't there now.

Anything else stays as it was: the new file is a new song and the old row is forgotten. The
scan applies each move in the same write that saves the new file's row (`repoint`), and a move
whose row changed since it was found is simply not made.
"""

from __future__ import annotations

import os
import sqlite3
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from selecta import flags, longpaths
from selecta.engine_store import library_rows

SAME_LENGTH_S = 1.5
"""How far apart two lengths may be and still be the same audio, as a folder relink allows."""


@dataclass(frozen=True)
class Move:
    song_id: int
    old: str
    content_hash: str
    audio_id: str


def find_moves(
    conn: Any,
    fresh: Iterable[dict],
    missing: Iterable[str],
    check: Callable[[], None] = lambda: None,
) -> dict[str, Move]:
    """The moves to make, by new path. `fresh` are the records of files the library didn't know
    before this scan (path, size, mtime, duration); `missing` the paths it is about to forget.
    `check` runs before each read and raises to stop the scan."""
    from selecta.engine_store.song_hashes import hash_both

    gone = sorted(missing)
    fresh = [record for record in fresh if record.get("path")]
    if not gone or not fresh or not flags.on("library.moved_files"):
        return {}
    with library_rows.reading(conn) as source:
        rows = _gone_rows(source, gone)
    if not rows:
        return {}
    read: dict[str, tuple[str, str]] = {}
    for record in fresh:
        if not any(_could_be(record, row) for row in rows):
            continue
        check()
        found = hash_both(Path(record["path"]), record["size"], record["mtime"], audio=True)
        if found is not None and found[1]:
            read[record["path"]] = (found[0], str(found[1]))
    if not read:
        return {}
    claims = Counter(audio_id for _, audio_id in read.values())
    with library_rows.reading(conn) as source:
        holders = _holders(source, sorted(claims))
    by_id = {row["audio_id"]: row for row in rows}
    moves = {}
    for path, (content_hash, audio_id) in read.items():
        row = by_id.get(audio_id)
        if row is None or claims[audio_id] != 1 or holders.get(audio_id) != 1:
            continue
        if os.path.lexists(longpaths.os_path(row["path"])):
            continue  # the old file is back: two places now, never a move
        moves[path] = Move(int(row["id"]), str(row["path"]), content_hash, audio_id)
    return moves


def _gone_rows(source: Any, gone: list[str]) -> list[dict]:
    """The rows at the paths about to be forgotten that have an audio id."""
    found: list[dict] = []
    try:
        for start in range(0, len(gone), 500):
            part = gone[start : start + 500]
            marks = ",".join("?" for _ in part)  # S608 below: only these `?` go into the text
            found += [
                {"id": row[0], "path": row[1], "audio_id": row[2], "duration": row[3]}
                for row in source.execute(
                    "SELECT id, path, audio_id, duration FROM songs "  # noqa: S608
                    f"WHERE path IN ({marks}) AND audio_id IS NOT NULL AND audio_id != ''",
                    part,
                )
            ]
    except sqlite3.OperationalError:
        return []  # a library without the column (core.engine_store off): nothing to match on
    return found


def _holders(source: Any, ids: list[str]) -> dict[str, int]:
    """How many rows of the whole library have each of these audio ids."""
    counts: dict[str, int] = {}
    for start in range(0, len(ids), 500):
        part = ids[start : start + 500]
        marks = ",".join("?" for _ in part)  # S608 below: only these `?` go into the text
        rows = source.execute(
            f"SELECT audio_id, count(*) FROM songs WHERE audio_id IN ({marks}) "  # noqa: S608
            "GROUP BY audio_id",
            part,
        )
        counts.update({row[0]: int(row[1]) for row in rows})
    return counts


def _could_be(record: dict, row: dict) -> bool:
    """Whether a new file is worth reading for this missing song: an audio id belongs to one kind
    of file, and a tag edit never changes a song's length."""
    if Path(record["path"]).suffix.lower() != Path(row["path"]).suffix.lower():
        return False
    return abs(float(record.get("duration") or 0) - float(row["duration"] or 0)) <= SAME_LENGTH_S


def carry(record: dict, move: Move) -> None:
    """The hashes read for the move go with the new file's row, so the hash job needn't read it
    again and the song's features are found under the same audio id."""
    record["content_hash"] = move.content_hash
    record["audio_id"] = move.audio_id


def repoint(conn: sqlite3.Connection, new: str, move: Move) -> bool:
    """Move the row on the old path (no engine store), inside the scan's transaction. A row this
    scan already saved for the new file (`library.scan_resume` saves as it reads) goes first;
    when something already points at it, the move is not made."""
    try:
        conn.execute("DELETE FROM songs WHERE path = ? AND id != ?", (new, move.song_id))
    except sqlite3.IntegrityError:
        return False
    changed = conn.execute(
        "UPDATE songs SET path = ? WHERE id = ? AND path = ?", (new, move.song_id, move.old)
    ).rowcount
    return bool(changed)


__all__ = ["Move", "carry", "find_moves", "repoint"]
