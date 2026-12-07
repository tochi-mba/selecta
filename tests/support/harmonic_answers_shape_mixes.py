"""Helpers that test_harmonic_answers_shape_mixes.py shares with other test files.

They moved here so no test file imports another (T-20261207-43cf).
"""

from __future__ import annotations

from brain_helpers import song_info

from support.cloud_brain_routes import (
    fixture_cloud,  # noqa: F401
)

TEMPOS = (120.0, 121.0, 119.0, 122.0, 120.5, 118.5, 121.5, 120.0)


# song 1's shared bars end at bar 40 (80 s in, an "after chorus" line); song 2's start at bar 8
AS_RECORDED = {"a_bar": 32, "b_bar": 8, "bars": 8, "transpose": 0}


MOVED = {"a_bar": 32, "b_bar": 8, "bars": 8, "transpose": 5}


def _songs():
    return [
        song_info(number, seed, title=f"Song {seed}", artist=f"Artist {seed}", bpm=bpm)
        for number, (seed, bpm) in enumerate(zip(range(1, 9), TEMPOS, strict=True), start=1)
    ]
