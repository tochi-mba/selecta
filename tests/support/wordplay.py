"""Helpers that test_wordplay.py shares with other test files.

They moved here so no test file imports another (T-20261207-43cf).
"""

from selecta.lyrics.lrclib import Line
from selecta.lyrics.match import SongFacts

LATE = 60.0


def _song(*lines):
    filler = [
        Line(LATE + 30 + i * 3, LATE + 32 + i * 3, f"filler words number {i}") for i in range(6)
    ]
    return [Line(LATE + i * 4, LATE + 3 + i * 4, text) for i, text in enumerate(lines)] + filler


def _facts(artist, title="Untitled", duration=240.0):
    return SongFacts(artist, title, duration)
