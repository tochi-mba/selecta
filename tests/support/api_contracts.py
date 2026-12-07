"""Helpers that test_api_contracts.py shares with other test files.

They moved here so no test file imports another (T-20261207-43cf).
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from selecta import db, mix
from selecta.config import ANALYSIS_VERSION, Settings
from selecta.seams import SeamStore
from support.desktop_api import desktop_client


def _add(
    conn, song_id, title=None, artist="Someone", music=1, lyrics="synced", analysed=True, path=None
):
    conn.execute(
        "INSERT INTO songs(id,path,folder,size,mtime,duration,artist,title,is_music) "
        "VALUES(?,?,?,?,?,?,?,?,?)",
        (
            song_id,
            path or _a_real_file(song_id),
            "f",
            1,
            1.0,
            200.0,
            artist,
            title or f"Song {song_id:03d}",
            music,
        ),
    )
    if analysed:
        conn.execute(
            "INSERT INTO analysis(song_id,version,bpm,camelot) VALUES(?,?,?,?)",
            (song_id, ANALYSIS_VERSION, 100.0 + song_id, "8A"),
        )
    if lyrics:
        conn.execute("INSERT INTO lyrics(song_id,status) VALUES(?,?)", (song_id, lyrics))


_files: dict[str, Path] = {}


def _a_real_file(song_id):
    made = _files["folder"] / f"{song_id}.flac"
    made.write_bytes(b"x")
    return str(made)


@pytest.fixture(autouse=True, name="_somewhere_for_files")
def fixture_somewhere_for_files(tmp_path):
    _files["folder"] = tmp_path


@pytest.fixture(name="settings")
def fixture_settings(tmp_path):
    return Settings(tmp_path)


@pytest.fixture(name="conn")
def fixture_conn(settings):
    connection = db.connect(settings.db_path)
    yield connection
    connection.close()


@pytest.fixture(name="client")
def fixture_client(settings, conn, tmp_path, monkeypatch):
    for song_id in range(1, 8):
        _add(conn, song_id)
    conn.commit()

    def load_song(_conn, _settings, song_id):
        return SimpleNamespace(
            id=song_id,
            artist="Someone",
            title=f"Song {song_id}",
            vocals_known=True,
            bpm=120.0,
            camelot="8A",
            duration=200.0,
            bar_times=np.array([0.0, 2.0]),
            beats=np.array([0.0, 0.5, 1.0, 1.5, 2.0]),
            beats_per_bar=4,
            sections=[],
            lines=[],
        )

    monkeypatch.setattr("selecta.analysis.song.load_song", load_song)
    monkeypatch.setattr(
        "selecta.analysis.pipeline.load_features",
        lambda _settings, _song_id, _features=None: {
            "peaks": np.array([0, 128, 255], dtype=np.uint8)
        },
    )
    monkeypatch.setattr("selecta.planner.reel.load_library", lambda _conn, _settings: [])
    monkeypatch.setattr(
        SeamStore, "submit", lambda self, request, **_k: {"status": "queued", "key": request.key}
    )
    return desktop_client(settings, tmp_path / "no-web")


def _fill(conn, *songs, draft=None):
    for song in songs:
        mix.add_song(conn, song, None, draft)
