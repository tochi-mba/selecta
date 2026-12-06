"""A file moved or renamed inside a library folder stays the same song (`library.moved_files`,
T-20261125-48ce): its row takes the new path when the new file's audio id matches exactly one
song whose file has gone, and every refusal leaves the scan as it was before."""

from __future__ import annotations

import hashlib
import os
import shutil
import sqlite3
import time
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf
from mutagen.flac import FLAC

from selecta import db, flags
from selecta.config import ANALYSIS_VERSION, Settings
from selecta.engine_store import library, song_hashes
from selecta.library import moved, scan
from selecta.library.scan import ScanReport, scan_folder

STORE = "+core.engine_store"
PLAIN = "-core.engine_store"


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("SELECTA_HOME", str(tmp_path / "home"))
    settings = Settings(tmp_path / "home")
    settings.home.mkdir(parents=True)
    yield settings
    flags.use(None)
    library.forget(settings.db_path)


def _song(path: Path, seed: int, title: str) -> None:
    """A minute of its own noise, so each seed is other audio with its own audio id."""
    path.parent.mkdir(parents=True, exist_ok=True)
    noise = np.random.default_rng(seed).uniform(-0.3, 0.3, (6000, 2))
    sf.write(path, noise, 100, format="FLAC", subtype="PCM_16")
    _retitle(path, title)
    # settled an hour ago, so even a careful scan reads it
    os.utime(path, (time.time() - 3600, time.time() - 3600))


def _retitle(path: Path, title: str) -> None:
    facts = path.stat()
    tags = FLAC(path)
    tags["title"], tags["artist"] = title, "Someone"
    tags.save()
    # a moved file keeps its time; a retitled one is newer, and the scan reads it either way
    os.utime(path, (facts.st_atime, facts.st_mtime + 1))


def _scan(settings: Settings, root: Path, **options) -> ScanReport:
    conn = db.connect(settings.db_path)
    try:
        return scan_folder(conn, root, **options)
    finally:
        conn.close()


def _rows(settings: Settings) -> dict[str, dict]:
    conn = sqlite3.connect(settings.db_path)
    conn.row_factory = sqlite3.Row
    try:
        return {row["path"]: dict(row) for row in conn.execute("SELECT * FROM songs")}
    finally:
        conn.close()


def _one(settings: Settings, sql: str, *params) -> tuple | None:
    conn = sqlite3.connect(settings.db_path)
    try:
        return conn.execute(sql, params).fetchone()
    finally:
        conn.close()


def _library(settings: Settings, root: Path, path: str = "store", **songs: int) -> dict:
    """A scanned, hashed library of these songs (file name: seed), each analysed and corrected,
    left with the engine store on (`store`) or off (`plain`, the column still there)."""
    for name, seed in songs.items():
        _song(root / "a" / f"{name}.flac", seed, name.title())
    flags.use(STORE)
    _scan(settings, root)
    files = list(root.rglob("*.flac"))
    assert song_hashes.fill_all(library.store_for(settings.db_path)) == len(files)
    flags.use(PLAIN)
    db._CHECKED.clear()
    conn = db.connect(settings.db_path)
    try:
        for row in conn.execute("SELECT id FROM songs").fetchall():
            db.save_analysis(conn, row[0], {"version": ANALYSIS_VERSION, "bpm": 120.0})
            conn.execute(
                "INSERT INTO song_overrides(song_id, bpm, camelot) VALUES(?, 124.0, '9A')",
                (row[0],),
            )
        conn.commit()
    finally:
        conn.close()
    flags.use(STORE if path == "store" else PLAIN)
    db._CHECKED.clear()
    return _rows(settings)


@pytest.mark.parametrize("path", ["store", "plain", "resume"])
def test_a_moved_file_keeps_its_song(home, tmp_path, monkeypatch, path):
    root = tmp_path / "music"
    before = _library(home, root, "plain" if path == "plain" else "store", one=1, two=2)
    old = root / "a" / "one.flac"
    new = root / "b" / "renamed.flac"
    new.parent.mkdir()
    os.replace(old, new)
    expected = {str(new), str(root / "a" / "two.flac")}
    if path == "resume":
        # saving as it reads, the scan has already given the new file a row of its own
        monkeypatch.setattr(scan, "CHECKPOINT_EVERY", 1)
        _song(root / "c" / "later.flac", 3, "Later")
        expected.add(str(root / "c" / "later.flac"))
    report = _scan(home, root, checkpoint=path == "resume")
    assert (report.moved, report.removed) == (1, 0)
    after = _rows(home)
    assert set(after) == expected
    song = after[str(new)]
    assert song["id"] == before[str(old)]["id"]
    assert song["audio_id"] == before[str(old)]["audio_id"]
    assert song["content_hash"] == hashlib.sha256(new.read_bytes()).hexdigest()
    assert song["folder"] == "b"
    kept = _one(home, "SELECT bpm FROM analysis WHERE song_id=?", song["id"])
    corrected = _one(home, "SELECT bpm, camelot FROM song_overrides WHERE song_id=?", song["id"])
    assert kept == (120.0,) and corrected == (124.0, "9A")


def test_a_moved_and_retitled_file_keeps_its_song_with_its_new_tags(home, tmp_path):
    root = tmp_path / "music"
    before = _library(home, root, one=1, two=2)
    new = root / "b" / "renamed.flac"
    new.parent.mkdir()
    os.replace(root / "a" / "one.flac", new)
    _retitle(new, "A New Name")
    assert _scan(home, root).moved == 1
    song = _rows(home)[str(new)]
    assert song["id"] == before[str(root / "a" / "one.flac")]["id"]
    assert song["title"] == "A New Name"


def _refused(settings: Settings, root: Path, before: dict, report: ScanReport, new: Path) -> None:
    """The scan as it was before: the new file a new song, the old row forgotten."""
    assert report.moved == 0
    after = _rows(settings)
    assert str(root / "a" / "one.flac") not in after
    assert after[str(new)]["id"] not in {row["id"] for row in before.values()}


def test_two_copies_of_the_song_are_never_guessed_between(home, tmp_path):
    root = tmp_path / "music"
    _song(root / "a" / "copy.flac", 1, "One")
    before = _library(home, root, one=1, two=2)
    copy = before[str(root / "a" / "copy.flac")]
    assert copy["audio_id"] == before[str(root / "a" / "one.flac")]["audio_id"]
    new = root / "b" / "x.flac"
    new.parent.mkdir()
    os.replace(root / "a" / "one.flac", new)
    _refused(home, root, before, _scan(home, root), new)
    assert _rows(home)[str(root / "a" / "copy.flac")]["id"] == copy["id"]


def test_one_song_never_moves_to_two_places(home, tmp_path):
    root = tmp_path / "music"
    before = _library(home, root, one=1, two=2)
    new = root / "b" / "x.flac"
    new.parent.mkdir()
    shutil.copy2(root / "a" / "one.flac", root / "b" / "y.flac")
    os.replace(root / "a" / "one.flac", new)
    report = _scan(home, root)
    _refused(home, root, before, report, new)
    assert report.removed == 1 and str(root / "b" / "y.flac") in _rows(home)


def test_a_song_of_another_folder_is_left_where_it_is(home, tmp_path):
    root = tmp_path / "music"
    before = _library(home, root / "first", one=1, two=2)
    new = tmp_path / "music" / "second" / "x.flac"
    new.parent.mkdir(parents=True)
    os.replace(root / "first" / "a" / "one.flac", new)
    assert _scan(home, root / "second").moved == 0
    after = _rows(home)
    # the old row is the first folder's, which this scan doesn't look at
    old = str(root / "first" / "a" / "one.flac")
    assert after[old]["id"] == before[old]["id"]
    assert after[str(new)]["id"] != before[old]["id"]


def test_songs_held_back_as_a_drive_away_are_never_moved(home, tmp_path):
    root = tmp_path / "music"
    before = _library(home, root, one=1, two=2)
    (root / "b").mkdir()
    for name in ("one", "two"):
        os.replace(root / "a" / f"{name}.flac", root / "b" / f"{name}.flac")
    report = _scan(home, root, careful=True)
    assert (report.moved, report.held_back) == (0, 2)
    assert set(before) <= set(_rows(home))


@pytest.mark.parametrize("off", ["-library.moved_files", "-library.audio_identity"])
def test_with_the_flag_off_a_moved_file_is_a_new_song(home, tmp_path, off):
    root = tmp_path / "music"
    before = _library(home, root, one=1, two=2)
    flags.use(f"{STORE} {off}")
    new = root / "b" / "x.flac"
    new.parent.mkdir()
    os.replace(root / "a" / "one.flac", new)
    report = _scan(home, root)
    _refused(home, root, before, report, new)
    assert report.removed == 1


def test_a_song_without_an_audio_id_is_not_read_for(home, tmp_path, monkeypatch):
    root = tmp_path / "music"
    before = _library(home, root, one=1, two=2)
    conn = sqlite3.connect(home.db_path)
    conn.execute("UPDATE songs SET audio_id = NULL")
    conn.commit()
    conn.close()
    new = root / "b" / "x.flac"
    new.parent.mkdir()
    os.replace(root / "a" / "one.flac", new)
    monkeypatch.setattr(song_hashes, "hash_both", lambda *a, **k: pytest.fail("an extra read"))
    _refused(home, root, before, _scan(home, root), new)


def test_a_scan_that_misses_nothing_reads_nothing_more(home, tmp_path, monkeypatch):
    root = tmp_path / "music"
    _library(home, root, one=1)
    _song(root / "b" / "new.flac", 3, "New")
    monkeypatch.setattr(song_hashes, "hash_both", lambda *a, **k: pytest.fail("an extra read"))
    report = _scan(home, root)
    assert (report.moved, report.new_or_changed) == (0, 1)


def test_the_old_file_back_in_its_place_is_never_a_move(home, tmp_path):
    root = tmp_path / "music"
    before = _library(home, root, one=1, two=2)
    old = root / "a" / "one.flac"
    new = root / "b" / "x.flac"
    new.parent.mkdir()
    shutil.copy2(old, new)
    facts = new.stat()
    fresh = [{"path": str(new), "size": facts.st_size, "mtime": facts.st_mtime, "duration": 60.0}]
    conn = db.connect(home.db_path)
    try:
        # as if the listing missed it and it is there again by the time the scan checks
        assert moved.find_moves(conn, fresh, [str(old)]) == {}
        old.unlink()
        found = moved.find_moves(conn, fresh, [str(old)])
    finally:
        conn.close()
    assert found[str(new)].song_id == before[str(old)]["id"]
