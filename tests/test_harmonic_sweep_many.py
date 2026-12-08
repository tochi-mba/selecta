"""One song against many (`discovery.sweep_many`) finds what the Desktop's sweep finds, pair
by pair.

The Desktop's exhaustive sweep hands each pair to `audio_links([a, b], 2)`. Synthetic songs share
chord runs at random places and transpositions, with silent bars, held chords, short songs, songs
without chroma and repeated artists, and every pair's links must come out the same: the same
kinds, bars, transposition, seconds and scores (to 1e-9). Numbers only, no audio.
"""

from __future__ import annotations

import time

import numpy as np
import pytest
from support.discovery_search import _song

from selecta.analysis.song import SongInfo
from selecta.discovery.search import audio_links
from selecta.discovery.sweep_many import links_against, sheet


def _chord(root: int, minor: bool) -> np.ndarray:
    bar = np.full(12, 0.05)
    for step in (0, 3, 7) if minor else (0, 4, 7):
        bar[(root + step) % 12] = 1.0
    return bar


def _library(seed: int, count: int) -> list[SongInfo]:
    rng = np.random.default_rng(seed)
    runs = [
        [_chord(int(root), bool(minor)) for root, minor in zip(rng.integers(0, 12, 8),
                                                               rng.integers(0, 2, 8),
                                                               strict=True)]
        for _ in range(5)
    ]
    songs = []
    for index in range(count):
        bars = int(rng.integers(6, 110))
        chroma = rng.random((bars, 12)) ** 3
        if rng.random() < 0.7 and bars >= 10:
            run = runs[int(rng.integers(0, len(runs)))]
            at, shift = int(rng.integers(0, bars - 8)), int(rng.integers(0, 12))
            for step in range(8):
                chroma[at + step] = np.roll(run[step], shift) + rng.random(12) * 0.05
        if rng.random() < 0.2:
            chroma[int(rng.integers(0, bars))] = 0.0  # a silent bar
        if rng.random() < 0.1 and bars >= 9:
            chroma[:9] = chroma[0]  # a held chord
        song = _song(index + 1, chroma.astype(np.float32))
        song.artist = f"Artist {int(rng.integers(0, count // 3 + 1))}"
        songs.append(song)
    songs.append(_song(count + 1, None))
    return songs


def _desktop(a: SongInfo, b: SongInfo) -> list[tuple]:
    found: list[tuple] = []
    audio_links([a, b], 2, lambda *row: found.append(row), seed=0)
    return found


def _same(want: list[tuple], have: list[tuple]) -> bool:
    if [row[:3] for row in want] != [row[:3] for row in have]:
        return False
    for (*_, payload_a, score_a), (*_, payload_b, score_b) in zip(want, have, strict=True):
        if list(payload_a) != list(payload_b) or abs(score_a - score_b) > 1e-9:
            return False
        for key, value in payload_a.items():
            other = payload_b[key]
            if isinstance(value, float) and abs(value - other) > 1e-9:
                return False
            if not isinstance(value, float) and value != other:
                return False
    return True


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_every_pair_finds_what_the_desktop_sweep_finds(seed):
    songs = _library(seed, 30)
    sheets = [made for made in (sheet(song) for song in songs) if made is not None]
    assert len(sheets) == 30  # the song without chroma is skipped, as the sweep skips it
    found = {}
    for index, one in enumerate(sheets):
        for a, b, links in links_against(one, sheets[:index]):
            found[(a, b)] = links
    by_id = {song.id: song for song in songs}
    sequences = 0
    for (a, b), links in found.items():
        assert a < b
        want = _desktop(by_id[a], by_id[b])
        assert _same(want, links), (a, b, want, links)
        sequences += sum(1 for row in links if row[2] == "harmonic_sequence_candidate")
    assert len(found) == 30 * 29 // 2
    assert sequences > 5  # the shared runs were found, so the comparison above means something


def test_cousins_can_be_left_out():
    songs = _library(4, 20)
    sheets = [made for made in (sheet(song) for song in songs) if made is not None]
    with_them = links_against(sheets[0], sheets[1:])
    without = links_against(sheets[0], sheets[1:], cousins=False)
    assert [row for _, _, links in without for row in links] == [
        row for _, _, links in with_them for row in links if row[2] != "tonal_profile_cousin"
    ]


def test_one_song_against_hundreds_is_quick():
    rng = np.random.default_rng(0)
    songs = []
    for index in range(400):
        chroma = rng.random((int(rng.integers(80, 130)), 12)) ** 2
        song = _song(index + 1, chroma.astype(np.float32))
        song.artist = f"Artist {index}"
        songs.append(song)
    sheets = [sheet(song) for song in songs]
    began = time.perf_counter()
    links_against(sheets[0], sheets[1:], cousins=False)
    # about 0.5 ms a pair on a laptop; the Desktop's pair at a time is about 12 ms
    assert time.perf_counter() - began < 400 * 0.006
