"""Older songs' bar features measured again in spare time (T-20261204-c728, T-20261126-07b5).

A song whose features file was written before the drum pattern and the tone bars is measured
again with its beats and key kept, once the library has nothing else to analyse; a failure leaves
the older analysis standing, and the flag off leaves everything as before.
"""

from __future__ import annotations

import json
import subprocess

import numpy as np
import pytest
from synth import make_track

from selecta import db, flags
from selecta.analysis import pipeline, refresh
from selecta.api_common import _Background
from selecta.config import ANALYSIS_VERSION, Settings

TRACK = make_track(bars=24)
FIRST_ARRAYS = ("chroma_bars", "mfcc_bars", "energy_bars", "rms_db_bars", "low_share_bars")


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("SELECTA_HOME", str(tmp_path / "home"))
    settings = Settings(tmp_path / "home")
    settings.features_dir.mkdir(parents=True)
    flags.use("")
    yield settings
    flags.use(None)


def _song(
    settings: Settings, song_id: int, *, behind=True, analysed=True, beats=True, folder="music"
):
    """A song of the library, analysed (or not) with a features file written before the newest
    bar features (`behind`) or after them."""
    conn = db.connect(settings.db_path)
    conn.execute(
        "INSERT INTO songs(id,path,folder,size,mtime,duration,artist,title,is_music) "
        "VALUES(?,?,?,?,?,?,?,?,1)",
        (song_id, f"{song_id}.wav", folder, 1, 1.0, 50.0, "Artist", f"Song {song_id}"),
    )
    conn.commit()
    if analysed:
        db.save_analysis(
            conn,
            song_id,
            {
                "version": ANALYSIS_VERSION,
                "bpm": 120.0,
                "key": "A minor",
                "camelot": "8A",
                "key_confidence": 0.9,
                "key_agrees_chroma": 1,
                "timings": {"beats": 20.0, "total": 30.0},
            },
        )
    conn.close()
    if not analysed:
        return
    arrays = {name: np.zeros((24, 12), np.float16) for name in FIRST_ARRAYS}
    if beats:
        arrays["raw_beats"] = TRACK.beats.astype(np.float32)
        arrays["raw_downbeats"] = TRACK.downbeats.astype(np.float32)
    if not behind:
        arrays.update({name: np.zeros(24, np.float16) for name in pipeline.NEWER_BAR_FEATURES})
    np.savez_compressed(pipeline.features_path(settings, song_id), **arrays)


def _row(settings: Settings, song_id: int) -> dict:
    conn = db.connect(settings.db_path)
    try:
        found = conn.execute("SELECT * FROM analysis WHERE song_id=?", (song_id,)).fetchone()
        return dict(found)
    finally:
        conn.close()


def _due(settings: Settings) -> bool:
    conn = db.connect(settings.db_path)
    try:
        return refresh.due(conn)
    finally:
        conn.close()


@pytest.fixture
def decoded(monkeypatch):
    """The synthetic track stands in for every song's audio; a path in `missing` can't be read."""
    missing: set[str] = set()

    def decode(path, *args, **kwargs):
        if str(path) in missing:
            raise OSError("The file is not there.")
        return TRACK.audio

    monkeypatch.setattr(pipeline.audio, "decode", decode)
    return missing


def test_a_file_written_before_the_newest_bar_features_is_behind(home):
    _song(home, 1)
    _song(home, 2, behind=False)
    assert pipeline.features_behind(home, 1)
    assert not pipeline.features_behind(home, 2)
    assert not pipeline.features_behind(home, 3)  # no file: it waits for its first analysis
    with np.load(pipeline.features_path(home, 2)) as data:
        arrays = {name: data[name] for name in data.files}
    del arrays["tone_low_bars"], arrays["tone_high_bars"]  # a drum pattern, but no tone bars
    np.savez_compressed(pipeline.features_path(home, 2), **arrays)
    assert pipeline.features_behind(home, 2)


def test_an_older_song_is_measured_again_keeping_its_beats_key_and_times(home, decoded):
    _song(home, 1)
    _song(home, 2, behind=False)
    current = pipeline.features_path(home, 2).stat().st_mtime_ns
    assert _due(home)
    # NO_MODELS has no beat tracker: a refresh that ran Beat This would fail here
    assert refresh.run(home) == 1
    assert not pipeline.features_behind(home, 1)
    with np.load(pipeline.features_path(home, 1)) as data:
        assert np.array_equal(data["raw_beats"], TRACK.beats.astype(np.float32))
        assert data["pattern_bars"].shape[0] == data["tone_low_bars"].shape[0] > 0
    row = _row(home, 1)
    assert row["error"] is None and row["version"] == ANALYSIS_VERSION
    assert (row["key"], row["camelot"], row["key_confidence"]) == ("A minor", "8A", 0.9)
    assert row["bpm"] == pytest.approx(120.0, abs=0.5)
    assert json.loads(row["timings"]) == {"beats": 20.0, "total": 30.0}
    assert pipeline.features_path(home, 2).stat().st_mtime_ns == current
    assert not _due(home)  # done for this revision: the watcher stops starting it
    assert refresh.run(home) == 0


def test_a_song_that_fails_keeps_its_older_analysis_and_is_not_tried_again(home, decoded):
    _song(home, 1)
    _song(home, 2, beats=False)  # no beats kept to measure it with: never run Beat This again
    decoded.add("1.wav")
    before = (_row(home, 1), _row(home, 2))
    assert refresh.run(home) == 0
    assert (_row(home, 1), _row(home, 2)) == before
    conn = db.connect(home.db_path)
    try:
        kept = db.preference(conn, refresh.STATE)
    finally:
        conn.close()
    assert kept["failed"] == [1, 2] and kept["done"]
    decoded.clear()
    assert refresh.run(home) == 0  # tried once for this revision


def test_it_waits_for_the_library_a_pause_and_its_flag(home, decoded):
    _song(home, 1, folder="Music/House")
    _song(home, 2, analysed=False)
    assert not _due(home)  # a song still waits for its first analysis
    conn = db.connect(home.db_path)
    try:
        db.save_analysis(conn, 2, {"version": ANALYSIS_VERSION, "error": "no steady beat found"})
        assert refresh.due(conn)
        db.set_preference(conn, "analysis_paused", True)
        assert not refresh.due(conn)
        db.set_preference(conn, "analysis_paused", False)
        assert [row["id"] for row in refresh.on_demand(conn, home, "house")] == [1]
        assert refresh.on_demand(conn, home, "techno") == []
        flags.use("-analysis.refresh_bar_features")
        assert not refresh.due(conn)
        assert refresh.on_demand(conn, home) == []
        # off, a failed analysis of an analysed song is saved as it always was
        decoded.add("1.wav")
        assert pipeline.analyse_song(conn, home, db.song_by_id(conn, 1), pipeline.NO_MODELS) is None
    finally:
        conn.close()
    assert _row(home, 1)["error"] == "OSError: The file is not there."


def test_the_library_watcher_starts_one_refresh_process(home, monkeypatch):
    started = []

    class Process:
        def __init__(self, args, **kwargs):
            self.args, self.env, self.ended = args, kwargs["env"], None
            started.append(self)

        def poll(self):
            return self.ended

    monkeypatch.setattr(subprocess, "Popen", Process)
    background = _Background(home.home)
    background.refresh_features()
    background.refresh_features()
    assert len(started) == 1
    assert started[0].args[1:] == ["-m", "selecta.analysis.refresh"]
    assert started[0].env["SELECTA_HOME"] == str(home.home)
    started[0].ended = 0
    background.refresh_features()
    assert len(started) == 2
