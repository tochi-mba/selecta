"""Helpers that test_discovery_search.py shares with other test files.

They moved here so no test file imports another (T-20261207-43cf).
"""

import numpy as np

from selecta.analysis.song import SongInfo


def _song(song_id: int, chroma: np.ndarray | None) -> SongInfo:
    bars = len(chroma) if chroma is not None else 4
    return SongInfo(
        id=song_id,
        path=f"{song_id}.wav",
        artist=f"Artist {song_id}",
        title=f"Song {song_id}",
        genre=None,
        family="other",
        duration=60.0,
        bpm=120.0,
        beats=np.arange(bars * 4, dtype=float) * 0.5,
        bar_starts=np.arange(0, bars * 4, 4),
        beats_per_bar=4,
        constant_tempo=True,
        grid_confidence=1.0,
        sections=[],
        camelot="8A",
        key_confidence=1.0,
        lufs=-14.0,
        peak_db=-2.0,
        energy=0.5,
        energy_bars=np.ones(4, dtype=np.float32),
        low_share_bars=np.ones(4, dtype=np.float32) * 0.3,
        chroma_bars=chroma,
    )
