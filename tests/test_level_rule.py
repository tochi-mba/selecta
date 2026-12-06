"""One rule for the level a song plays at (T-20261204-c3e4): `analysis.song.level_db` on the
Desktop and in the cloud, `gainDb` on a device (web/src/engine/level.ts). They differed where a
loudness was no finite number: silence measures minus infinity, which Python lifted 24 dB on the
strength of the peak alone where a device left the song at 0, and a peak that wasn't a number
let Python raise the song to the target where a device left it. web/src/engine/level.test.ts
holds the browser to the same table."""

from __future__ import annotations

import math

import pytest

from selecta import hosted_pairs, hosted_render
from selecta.analysis.song import level_db

INF = math.inf
NAN = math.nan

# (loudness LUFS, sample peak dB, level dB): the same rows as web/src/engine/level.test.ts
RULE = [
    (-8.0, -0.2, -6.0),  # a loud master comes down to the target
    (-20.0, -3.0, 2.0),  # a quiet song is raised only as far as its peak allows
    (-30.0, -20.0, 16.0),
    (-70.0, -50.0, 24.0),  # a near-silent file is raised 24 dB at most (C16)
    (60.0, 70.0, -60.0),  # and a pathological reading lowered 60 dB at most
    (-INF, -120.0, 0.0),  # silence, as `features.loudness` measures it: left where it is
    (-INF, -90.0, 0.0),
    (-INF, -INF, 0.0),
    (NAN, -3.0, 0.0),  # a measurement that failed changes nothing
    (-20.0, NAN, 0.0),
    (NAN, NAN, 0.0),
    (-14.0, INF, 0.0),
]


@pytest.mark.parametrize(("lufs", "peak", "level"), RULE)
def test_a_song_plays_at_the_one_rules_level(lufs, peak, level):
    assert level_db(lufs, peak) == pytest.approx(level)
    assert hosted_render.gain_db((lufs, peak)) == pytest.approx(level)


@pytest.mark.parametrize(("lufs", "peak", "level"), RULE)
def test_the_cloud_preview_names_the_same_level_or_none_for_a_song_with_no_number(
    lufs, peak, level
):
    if math.isfinite(lufs) and math.isfinite(peak):
        assert hosted_pairs.worker_gain_db((lufs, peak)) == pytest.approx(level)
    else:
        # so the pair plays live rather than at a guess
        assert hosted_pairs.worker_gain_db((lufs, peak)) is None
