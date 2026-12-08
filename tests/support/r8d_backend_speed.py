"""Helpers that test_r8d_backend_speed.py shares with other test files.

They moved here so no test file imports another (T-20261207-43cf).
"""

from __future__ import annotations

import json

import numpy as np
import pytest

from selecta import db
from selecta.analysis.pipeline import features_path
from selecta.config import ANALYSIS_VERSION, Settings


def _library(settings: Settings, songs: int = 6, links: int = 400):
    settings.ensure_dirs()
    conn = db.connect(settings.db_path)
    bars = 32
    beats = np.arange(bars * 4) * 0.5
    for n in range(songs):
        song_id = conn.execute(
            "INSERT INTO songs(path,folder,size,mtime,duration,artist,title,is_music) "
            "VALUES(?,?,?,?,?,?,?,1)",
            (f"/music/{n}.flac", "/music", 1, 1.0, 64.0, f"Artist {n}", f"Title {n}"),
        ).lastrowid
        np.savez_compressed(
            features_path(settings, song_id),
            beats=beats,
            bar_starts=np.arange(0, beats.size, 4).astype(np.int32),
            raw_beats=beats.astype(np.float32),
            raw_downbeats=beats[::4].astype(np.float32),
            chroma_bars=np.zeros((bars, 12), np.float16),
            mfcc_bars=np.zeros((bars, 20), np.float16),
            energy_bars=np.full(bars, 0.5, np.float16),
            rms_db_bars=np.full(bars, -14.0, np.float16),
            low_share_bars=np.full(bars, 0.3, np.float16),
            peaks=np.zeros(2000, np.uint8),
        )
        db.save_analysis(
            conn,
            song_id,
            {
                "version": ANALYSIS_VERSION,
                "bpm": 120.0,
                "constant_tempo": 1,
                "grid_confidence": 0.9,
                "beats_per_bar": 4,
                "key": "A minor",
                "camelot": "8A",
                "key_confidence": 0.9,
                "key_agrees_chroma": 1,
                "lufs": -14.0,
                "peak_db": -2.0,
                "energy": 0.5,
                "sections": [
                    {
                        "start_bar": 0,
                        "end_bar": bars,
                        "label": "verse",
                        "energy": 0.5,
                        "group": 0,
                        "chorus_prob": 0.2,
                    }
                ],
                "timbre": [0.0] * 26,
                "timings": {},
            },
        )
        conn.execute("INSERT INTO lyrics(song_id,status) VALUES(?,?)", (song_id, "instrumental"))
    for i in range(links):
        conn.execute(
            "INSERT INTO seam_book(song_a,song_b,kind,payload,score) VALUES(?,?,?,?,?)",
            (1 + i % songs, 1 + (i + 1) % songs, "lyric_link", json.dumps({"i": i}), i / links),
        )
    conn.execute("INSERT INTO ratings(seam_id,song_a,song_b,method,rating) VALUES(1,1,2,'auto',4)")
    conn.commit()
    return conn


@pytest.fixture(name="settings")
def fixture_settings(tmp_path):
    return Settings(tmp_path / "home")


@pytest.fixture(name="conn")
def fixture_conn(settings):
    connection = _library(settings)
    yield connection
    connection.close()
