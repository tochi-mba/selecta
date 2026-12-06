from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import soundfile as sf
from helpers import song_from_track
from synth import make_track

from selecta.config import SAMPLE_RATE
from selecta.render import setmix
from selecta.render.setmix import join


def test_join_crossfades_without_changing_channels():
    a = np.ones((SAMPLE_RATE, 2), dtype=np.float32)
    b = np.zeros((SAMPLE_RATE, 2), dtype=np.float32)
    mixed = join([a, b], seam_seconds=0.1)
    assert mixed.shape == (int(1.9 * SAMPLE_RATE), 2)
    seam = mixed[int(0.9 * SAMPLE_RATE) : SAMPLE_RATE]
    assert seam[0, 0] > seam[-1, 0]


def test_join_accepts_short_transition_pieces():
    a = np.ones((100, 2), dtype=np.float32)
    b = np.zeros((50, 2), dtype=np.float32)
    assert join([a, b]).shape[1] == 2


def test_a_set_plays_each_clip_whole_as_the_player_does(tmp_path, monkeypatch):
    """T-20261204-d395: a clip's few seconds of B play whole even when the next transition comes
    soon after them, and the song carries on from the clip's end, as the browser plays it."""
    songs = [song_from_track(tmp_path, f"s{n}", make_track(bars=24, seed=n)) for n in range(3)]
    clip = np.full((2 * SAMPLE_RATE, 2), 0.1, np.float32)
    clip[SAMPLE_RATE:] = 0.2  # the clip's preview of B
    cues = [(20.0, 10.0), (12.0, 8.0)]  # (A's second it starts on, B's second it hands over on)
    choices = iter(
        SimpleNamespace(
            report=SimpleNamespace(passed=True),
            rendered=SimpleNamespace(
                audio=clip,
                script=SimpleNamespace(style="cut", a_source_start=a, b_source_end=b),
            ),
        )
        for a, b in cues
    )
    monkeypatch.setattr(setmix, "_choose_after", lambda *_args: next(choices))
    monkeypatch.setattr(setmix.dsp, "limit", lambda audio: audio)
    output = tmp_path / "set.wav"
    setmix.render_set(songs, output, log=lambda _line: None)
    mixed, _ = sf.read(output, dtype="float32", always_2d=True)
    seam = setmix.seam_samples(SAMPLE_RATE)
    # song 1 from 0 to 20 s, the clip, song 2 from 10 to 12 s, the clip, song 3 from 8 s on
    second = SAMPLE_RATE
    assert mixed.shape[0] == 20 * second + 2 * second + 2 * second + 2 * second + (
        int(round(songs[2].duration * second)) - 8 * second
    )
    for first in (20 * second, 24 * second):
        held = mixed[first + seam : first + 2 * second - seam]
        assert np.allclose(held[: second - seam], 0.1, atol=1e-4)
        assert np.allclose(held[second - seam :], 0.2, atol=1e-4), "the preview plays whole"
    audio, _ = sf.read(songs[1].path, dtype="float32", always_2d=True)
    gain = np.float32(10.0 ** (songs[1].gain_db / 20.0))
    native = audio[10 * second + seam : 12 * second - seam] * gain
    assert np.allclose(mixed[22 * second + seam : 24 * second - seam], native, atol=1e-4)
