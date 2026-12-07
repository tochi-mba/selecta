"""Helpers that test_dj_craft_mashup.py shares with other test files.

They moved here so no test file imports another (T-20261207-43cf).
"""

from __future__ import annotations

from dataclasses import replace

import numpy as np

from selecta.analysis.song import Cue, SongInfo

PARTS = [("intro", 0, 8), ("verse", 8, 16), ("chorus", 16, 24)]


def _song(song_id: int, start: float = 0.1, bpm: float = 124.0, seconds: float = 92.0, **more):
    period = 60.0 / bpm
    beats = np.arange(start, seconds - 0.2, period)
    beats = beats[: beats.size // 4 * 4]
    bars = beats.size // 4
    voice = np.zeros(bars, dtype=np.float32)
    voice[8:24] = 0.8
    sections = [{"label": label, "start_bar": s, "end_bar": e} for label, s, e in PARTS]
    sections.append({"label": "outro", "start_bar": 24, "end_bar": bars})
    info = SongInfo(
        id=song_id,
        path=f"synthetic/{song_id}.wav",
        artist="Synthetic",
        title=f"song {song_id}",
        genre=None,
        family="dance",
        duration=seconds,
        bpm=bpm,
        beats=beats,
        bar_starts=np.arange(0, bars * 4, 4),
        beats_per_bar=4,
        constant_tempo=True,
        grid_confidence=1.0,
        sections=sections,
        camelot="8A",
        key_confidence=0.5,
        lufs=-14.0,
        peak_db=-3.0,
        energy=0.5,
        energy_bars=np.full(bars, 0.5),
        low_share_bars=np.full(bars, 0.3),
        vocal_bars=voice,
    )
    return replace(info, **more) if more else info


def _pair():
    a = _song(1)
    voice = a.vocal_bars.copy()
    voice[15] = 0.2  # a breath where B plays its fill
    a = replace(a, vocal_bars=voice)
    b = _song(2, start=0.3)
    energy = np.full(b.bar_starts.size, 0.4)
    energy[8:] = 0.6
    return a, replace(b, energy_bars=energy)


def _cue(song: SongInfo, bar: int, kind: str = "phrase") -> Cue:
    return Cue(bar, song.bar_time(bar), kind, 0.9, 8)
