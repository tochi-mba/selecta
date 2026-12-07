"""Helpers that test_transition_craft_2.py shares with other test files.

They moved here so no test file imports another (T-20261207-43cf).
"""

from __future__ import annotations

import numpy as np

from selecta.analysis.song import SongInfo
from selecta.lyrics.lrclib import Line


def _sections(*spans) -> list[dict]:
    return [{"start_bar": s, "end_bar": e, "label": label} for s, e, label in spans]


SHORT_OUTRO = _sections(
    (0, 8, "intro"),
    (8, 24, "verse"),
    (24, 32, "chorus"),
    (32, 44, "verse"),
    (44, 48, "outro"),
    (48, 56, "chorus"),
)


SHORT_OUTRO_SUNG = [*range(8, 44), *range(48, 56)]


LONG_OUTRO = _sections(
    (0, 8, "intro"), (8, 24, "verse"), (24, 32, "chorus"), (32, 48, "outro"), (48, 56, "chorus")
)


LONG_OUTRO_SUNG = [*range(8, 32), *range(48, 56)]


INCOMING = _sections((0, 16, "verse"), (16, 24, "chorus"), (24, 40, "verse"), (40, 56, "chorus"))


INCOMING_SUNG = [*range(1, 15), *range(16, 56)]


def song(
    song_id: int,
    bpm: float,
    sections: list[dict],
    sung: list[int],
    bars: int = 56,
    family: str = "dance",
    vocals_known: bool = True,
    shaded: bool = False,
    start: float = 0.2,
) -> SongInfo:
    """Facts for a song on an exact grid, as tools/device_render_golden.py places its hits."""
    period = 60.0 / bpm
    duration = start + (bars + 0.5) * 4 * period + 0.3
    beats = start + period * np.arange(bars * 4)
    lines = [
        Line(float(beats[bar * 4]) + 0.05, float(beats[bar * 4]) + 4 * period - 0.25, "la")
        for bar in sung
    ]
    rng = np.random.default_rng(song_id)
    return SongInfo(
        id=song_id,
        path=f"synthetic/{song_id}.wav",
        artist="Synthetic",
        title=f"song {song_id}",
        genre=None,
        family=family,
        duration=duration,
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
        lines=lines if vocals_known else [],
        vocals_known=vocals_known,
        chroma_bars=rng.random((bars, 12)) if shaded else None,
        rms_db_bars=-14.0 + rng.normal(0.0, 0.5, bars) if shaded else None,
    )


def short_outro(song_id: int = 1, bpm: float = 124.0, **kw) -> SongInfo:
    return song(song_id, bpm, SHORT_OUTRO, SHORT_OUTRO_SUNG, **kw)


def long_outro(song_id: int = 2, bpm: float = 124.0, **kw) -> SongInfo:
    return song(song_id, bpm, LONG_OUTRO, LONG_OUTRO_SUNG, **kw)


def incoming(song_id: int, bpm: float, **kw) -> SongInfo:
    return song(song_id, bpm, INCOMING, INCOMING_SUNG, **kw)


def pairs() -> dict[str, tuple[SongInfo, SongInfo]]:
    """The table the baseline was captured on."""
    return {
        "short outro, same tempo": (short_outro(), incoming(3, 124.0)),
        "long outro, same tempo": (long_outro(), incoming(3, 124.0)),
        "short outro, 6 percent": (short_outro(), incoming(4, 131.5)),
        "long outro, 6 percent": (long_outro(), incoming(4, 131.5)),
        "long outro, 10 percent": (long_outro(), incoming(5, 136.6)),
        "long outro, 3.2 percent": (long_outro(), incoming(6, 128.0)),
        "long outro, half time": (long_outro(), incoming(7, 62.0)),
        "rap, short outro": (
            short_outro(8, 92.0, family="hiphop"),
            incoming(9, 92.0, family="hiphop"),
        ),
        "short outro, vocals unknown": (short_outro(), incoming(10, 124.0, vocals_known=False)),
        "long outro, measured bars": (
            long_outro(11, shaded=True),
            incoming(12, 124.0, shaded=True),
        ),
    }
