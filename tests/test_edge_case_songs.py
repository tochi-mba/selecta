"""Songs the planner was never tuned on, on the Desktop (T-20261125-f6ce).

One synthetic fixture of each kind goes through the Desktop's analysis, its planning and its
render without an error, and each gets a clean cut at worst: no beat, three and six to the bar, a
drifting live tempo, a very short song, long silence at either end, a mono file and a 96 kHz
file. Beat This is stood in for by what a tracker hears in each (the fixture's own beats, none
in a song with no beat), so the rest of the analysis is the real one, from the file decoded as the
app decodes it. A song with no beat is never mix-ready, so it is never in a transition; a song
shorter than 45 seconds or longer than 15 minutes is set aside when the library is scanned.

The stem seams end on two seconds of B's own mix past the overlap (`stem_seam.TAIL_SECONDS`). A
song too short to give a stem seam a minute is never laid out in one, and a slow song whose file
ends inside those two seconds hears silence there, never a held sample.
"""

from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pytest
import soundfile as sf
import soxr
from audio_fixtures import beatless, drifting, in_metre, padded, steady
from helpers import song_from_track
from synth import SR, SynthTrack, make_track

import selecta.studio as studio_module
from selecta import db, flags
from selecta.analysis import pipeline
from selecta.analysis.song import load_song
from selecta.config import SAMPLE_RATE, Settings
from selecta.library.scan import classify
from selecta.planner.choose import choose_transition
from selecta.render import dsp
from selecta.render.stem_seam import TAIL_SECONDS
from selecta.stems import StemWindow
from selecta.studio import LANES, START_SHAPE, prepare_session, render_shape, why_no_studio

FIXTURES: dict[str, tuple[SynthTrack, int, int]] = {
    # name: (track, sample rate of the file, channels of the file)
    "four to the bar": (steady(bars=32), SR, 2),
    "no beat": (beatless(), SR, 2),
    "three to the bar": (in_metre(3, 120.0, 40), SR, 2),
    "six eight": (in_metre(6, 240.0, 32), SR, 2),
    "drifting tempo": (drifting(), SR, 2),
    "very short": (make_track(bpm=120.0, bars=12, seed=2), SR, 2),
    "silence at both ends": (padded(make_track(bpm=120.0, bars=32, seed=4)), SR, 2),
    "mono": (steady(bars=32, seed=6), SR, 1),
    "96 kHz": (steady(bars=32, seed=7), 96_000, 2),
}


@pytest.fixture(autouse=True)
def _no_stem_moves():
    """Every test here plans with the stem moves off (the session puts every flag back to its
    default before each test): each would split its windows with Demucs, minutes a pair."""
    flags.use("-stems")
    yield


@pytest.fixture(scope="module")
def library(tmp_path_factory):
    """Every fixture as a file in one library, analysed as the app analyses it. The stem moves
    are off: each would separate its windows with Demucs, minutes a pair; the stem seam's tail
    has its own test with stand-in stems (`test_a_stem_seam_whose_tail_runs_past_the_end_of_b`)."""
    home = tmp_path_factory.mktemp("edge-cases")
    settings = Settings(home)
    settings.features_dir.mkdir(parents=True)
    patch = pytest.MonkeyPatch()
    patch.setenv("SELECTA_HOME", str(home))
    flags.use("-stems")
    conn = db.connect(settings.db_path)
    ids = {}
    for number, (name, (track, rate, channels)) in enumerate(FIXTURES.items(), 1):
        audio = track.audio[:, :channels]
        if rate != SR:
            audio = soxr.resample(audio, SR, rate).astype(np.float32)
        path = home / f"{number}.flac"
        sf.write(path, audio, rate, subtype="PCM_24")
        conn.execute(
            "INSERT INTO songs(id,path,folder,size,mtime,duration,artist,title,is_music) "
            "VALUES(?,?,?,?,?,?,?,?,1)",
            (number, str(path), "music", 1, 1.0, len(track.audio) / SR, f"Artist {number}", name),
        )
        conn.commit()
        heard = (np.asarray(track.beats, float), np.asarray(track.downbeats, float))
        tracker = SimpleNamespace(raw=lambda _mono, _rate, heard=heard: heard)
        song = db.song_by_id(conn, number)
        pipeline.analyse_song(conn, settings, song, pipeline.Analysers(beats=tracker, key=None))
        ids[name] = number
    yield settings, conn, ids
    conn.close()
    flags.use(None)
    patch.undo()


def test_a_song_with_no_beat_is_never_mix_ready(library):
    _settings, conn, ids = library
    row = conn.execute("SELECT error FROM analysis WHERE song_id=?", (ids["no beat"],)).fetchone()
    assert row["error"] == "no steady beat found"
    assert not db.is_analysed(conn, ids["no beat"], pipeline.ANALYSIS_VERSION)


MIXED = [name for name in FIXTURES if name not in {"four to the bar", "no beat"}]


def _resampled(source, output, source_times, origin):
    """`dsp.stretch_to_warp` as a plain resample onto the warp, for the stand-in stems."""
    count = int(round((output[-1] - output[0]) * SAMPLE_RATE))
    times = output[0] + np.arange(count) / SAMPLE_RATE
    positions = (np.interp(times, output, source_times) - origin) * SAMPLE_RATE
    index = np.arange(source.shape[0])
    channels = [np.interp(positions, index, source[:, c]) for c in range(source.shape[1])]
    return np.stack(channels, axis=1).astype(np.float32), 0.0


@pytest.mark.parametrize("name", MIXED)
def test_every_other_kind_is_analysed_and_mixed_both_ways_a_cut_at_worst(library, name):
    settings, conn, ids = library
    assert db.is_analysed(conn, ids[name], pipeline.ANALYSIS_VERSION)
    song = load_song(conn, settings, ids[name])
    other = load_song(conn, settings, ids["four to the bar"])
    assert song.bar_starts.size >= 4 and np.isfinite(song.bpm) and song.bpm > 0
    for a, b in ((other, song), (song, other)):
        choice = choose_transition(a, b)
        audio = choice.rendered.audio
        assert audio.ndim == 2 and audio.shape[0] > SR, (a.title, b.title)
        assert np.isfinite(audio).all(), (a.title, b.title)
        assert float(np.max(np.abs(audio))) <= 1.0, (a.title, b.title)


def test_the_metre_and_the_silence_are_heard_as_they_are(library):
    settings, conn, ids = library
    assert load_song(conn, settings, ids["three to the bar"]).beats_per_bar == 3
    # the grid counts three or four to the bar: 6/8 heard as two dotted quarters to the bar is laid
    # out four to the bar, two of its bars to each of the grid's, so every bar the planner cuts on
    # starts on one of the song's own downbeats
    six = load_song(conn, settings, ids["six eight"])
    downbeats = FIXTURES["six eight"][0].downbeats
    assert six.beats_per_bar == 4 and six.bar_times.size >= 8
    assert np.abs(six.bar_times[:, None] - downbeats[None, :]).min(axis=1).max() < 0.03
    quiet = load_song(conn, settings, ids["silence at both ends"])
    # its bars start where the music does, not at the file's first second
    assert quiet.bar_time(0) == pytest.approx(12.5, abs=0.1)
    for name in ("mono", "96 kHz"):
        assert load_song(conn, settings, ids[name]).bpm == pytest.approx(120.0, abs=0.5)


def test_a_skit_and_a_two_hour_set_are_set_aside_when_the_library_is_scanned(tmp_path):
    songs = [
        {
            "folder": "music",
            "path": str(tmp_path / f"{n}.flac"),
            "duration": 200.0 + n,
            "title": f"Song {n}",
            "genre": None,
        }
        for n in range(4)
    ]
    songs += [
        {
            "folder": "music",
            "path": str(tmp_path / "skit.flac"),
            "duration": 20.0,
            "title": "Skit",
            "genre": None,
        },
        {
            "folder": "music",
            "path": str(tmp_path / "set.flac"),
            "duration": 7200.0,
            "title": "Live set",
            "genre": None,
        },
    ]
    classify(songs, set(), tmp_path)
    reasons = {song["title"]: (song["is_music"], song["set_aside_reason"]) for song in songs}
    assert reasons["Skit"] == (0, "shorter than 45 seconds")
    assert reasons["Live set"] == (0, "longer than 15 minutes")
    assert all(reasons[f"Song {n}"] == (1, None) for n in range(4))


@pytest.fixture
def stand_in_stems(tmp_path, monkeypatch):
    """Each stem is the song itself at a quarter of its level, cut to the window as Demucs cuts
    it, and the stretcher a plain resample (as `test_one_engine_stems.fake_stems`), so no model
    runs and nothing is written outside the test's own folder."""

    def separate(_settings, source, start, seconds=46.0):
        audio, rate = sf.read(source, dtype="float32", always_2d=True)
        piece = audio[int(round(start * rate)) : int(round((start + seconds) * rate))]
        folder = tmp_path / f"stems-{len(list(tmp_path.glob('stems-*')))}"
        folder.mkdir()
        for lane in LANES:
            sf.write(folder / f"{lane}.wav", piece * 0.25, rate, subtype="FLOAT")
        return StemWindow(**{lane: folder / f"{lane}.wav" for lane in LANES})

    monkeypatch.setattr(studio_module, "separate_window", separate)
    monkeypatch.setattr(dsp, "stretch_to_warp", _resampled)
    flags.use("-stems")  # no song is split for real; the studio splits its own windows
    yield Settings(tmp_path / "home")
    flags.use(None)


def test_a_stem_seam_whose_tail_runs_past_the_end_of_b(tmp_path, stand_in_stems):
    settings = stand_in_stems
    a = song_from_track(tmp_path, "a", make_track(bpm=60.0, bars=48, seed=11))
    # at 60 BPM the longest overlap is 64 seconds: B's file ends a second after it does, one beat
    # past the minute a stem seam needs from B
    whole = make_track(bpm=60.0, bars=17, seed=12)
    last = 16 * 4
    cut = int(round((whole.beats[last] + 1.0) * SR))
    keep = whole.downbeats <= whole.beats[last]
    b = song_from_track(
        tmp_path,
        "b",
        replace(
            whole,
            audio=whole.audio[:cut],
            beats=whole.beats[: last + 1],
            downbeats=whole.downbeats[keep],
        ),
    )
    a.id, b.id = 11, 12
    session = prepare_session(settings, a, b, tmp_path / "session")
    b_end = session["b_points"][-1]
    assert session["bars"] == 16 and b_end == pytest.approx(float(b.beats[-1]))
    assert b.duration - b_end < TAIL_SECONDS  # the tail reads past the end of B's file
    assert flags.on("render.one_engine")
    rendered = render_shape(a, b, tmp_path / "session", session, START_SHAPE, settings=settings)
    seconds = float(session["seconds"])
    audio = rendered.audio
    assert audio.shape[0] == int(round((seconds + TAIL_SECONDS) * SAMPLE_RATE))
    assert np.isfinite(audio).all() and float(np.max(np.abs(audio))) <= 1.0
    # B plays to its last sample, then nothing: no held sample, no edge of a stretch
    ends = int(round((seconds + b.duration - b_end) * SAMPLE_RATE))
    assert float(np.max(np.abs(audio[ends - SAMPLE_RATE // 2 : ends - SAMPLE_RATE // 4]))) > 0.01
    assert float(np.max(np.abs(audio[ends + SAMPLE_RATE // 20 :]))) < 1e-4


def test_a_song_too_short_for_a_stem_seam_is_never_laid_out_in_one(tmp_path, stand_in_stems):
    settings = stand_in_stems
    a = song_from_track(tmp_path, "a", make_track(bpm=120.0, bars=64, seed=13))
    short = song_from_track(tmp_path, "short", make_track(bpm=120.0, bars=12, seed=14))
    for first, second in ((a, short), (short, a)):
        assert why_no_studio(first, second) == (
            "These two don't have enough clear bars to line their stems up."
        )
        with pytest.raises(ValueError, match="enough clear bars"):
            prepare_session(settings, first, second, tmp_path / "session")
    assert not list(tmp_path.glob("stems-*")), "nothing was split for a seam that can't be made"
