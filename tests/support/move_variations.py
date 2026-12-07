"""Helpers that test_move_variations.py shares with other test files.

They moved here so no test file imports another (T-20261207-43cf).
"""

from __future__ import annotations

import dataclasses

from brain_helpers import song_info

from selecta.analysis.song import Cue
from selecta.planner_core.variations.moment import Moment

NEUTRAL = Moment(
    bpm_a=120.0,
    bpm_b=120.0,
    beat_a=0.5,
    beat_b=0.5,
    bar_a=2.0,
    bar_b=2.0,
    bars=16,
    gap=0.0,
    family_change=False,
    playbook="pop_open_format",
    a_energy=0.5,
    a_trend=0.0,
    b_energy=0.5,
    lift=0.0,
    b_kind="phrase",
    b_hits=False,
    a_sings_end=0.4,
    a_sings_overlap=0.4,
    a_line_start=None,
    b_sings_in=0.4,
    b_runway=0.5,
    b_pickup=None,
    a_sub=0.45,
    b_sub=0.45,
    a_low=0.3,
    b_low=0.3,
    a_bright=1800.0,
    b_bright=1800.0,
    outro=False,
    phrase_line=False,
    a_voice_bars=2,
)


def _at(**changes) -> Moment:
    return dataclasses.replace(NEUTRAL, **changes)


def _song(song_id: int, bpm: float = 120.0, family: str = "dance"):
    made = song_info(song_id, song_id + 2, title=f"song {song_id}", artist="test", bpm=bpm)
    return dataclasses.replace(made, family=family)


def _cue(song, bar: int, kind: str = "phrase") -> Cue:
    return Cue(bar, song.bar_time(bar), kind, 0.9, 4)
