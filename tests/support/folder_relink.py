"""Helpers that test_folder_relink.py shares with other test files.

They moved here so no test file imports another (T-20261207-43cf).
"""

from __future__ import annotations

import json
from pathlib import Path

from mutagen.flac import FLAC

from selecta import db
from support.songs import tagged_flac


def _song(path: Path, title: str, artist: str = "Someone", seconds: float = 30.0) -> None:
    tagged_flac(path, title, artist, seconds=seconds)


def _record(conn, song_id: int, path: Path) -> None:
    tags = FLAC(path)
    conn.execute(
        "INSERT INTO songs(id,path,folder,size,mtime,duration,artist,title,is_music) "
        "VALUES(?,?,?,?,?,?,?,?,1)",
        (
            song_id,
            str(path),
            str(path.parent),
            path.stat().st_size,
            1.0,
            tags.info.length,
            tags["artist"][0],
            tags["title"][0],
        ),
    )


def _library(tmp_path: Path):
    """Two recordings in Music/old, recorded and rated, then the folder is moved to Music/new."""
    old = tmp_path / "Music" / "old"
    new = tmp_path / "Music" / "new"
    _song(old / "a.flac", "Café del Mar")
    _song(old / "Album" / "b.flac", "Second", artist="Other")
    conn = db.connect(tmp_path / "selecta.sqlite")
    _record(conn, 7, old / "a.flac")
    _record(conn, 9, old / "Album" / "b.flac")
    conn.execute("INSERT INTO ratings(song_a,song_b,method,rating) VALUES(7,9,'blend',5)")
    conn.execute(
        "INSERT INTO drafts(name,items) VALUES('Set',?)",
        (json.dumps([{"song_id": 7}, {"song_id": 9}]),),
    )
    db.set_preference(conn, "library_folders", [str(old)])
    conn.commit()
    old.rename(new)
    return conn, old, new
