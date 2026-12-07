"""One key-move rule for every harmonic suggestion (`chord_index.vocal_safe_shift`).

As recorded first, 1 or 2 semitones, 3 only onto bars known to have no singing, never 4 to 6: the
Desktop's pair-at-a-time search (`harmonic_sequence`), the account's sweep (`links_against`) and
both listings follow it, while answered pairs stay listed as they are. Numbers only, no audio.
"""

from __future__ import annotations

import numpy as np
from support.discovery_search import _song

from selecta.discovery.chord_index import (
    QUIET_SAFE,
    SUNG_SAFE,
    VOCAL_FREE,
    allowed_shifts,
    quiet_bars,
    rank_discovery_rows,
    vocal_safe_shift,
    window_quiet,
)
from selecta.discovery.search import audio_links, listed_rows
from selecta.discovery.sequence import harmonic_sequence
from selecta.discovery.sweep_many import best_links, links_against, sheet
from selecta.lyrics.lrclib import Line

RUN = np.eye(12)[[0, 4, 7, 2, 5, 9, 1, 6]]


def _with_run(at: int, shift: int, bars: int = 40, seed: int = 0) -> np.ndarray:
    """Quiet noise with RUN at `at`, moved `shift` semitones down (so moving it up meets RUN)."""
    rng = np.random.default_rng(seed)
    chroma = rng.random((bars, 12)) ** 3
    chroma[at : at + 8] = np.roll(RUN, -shift, axis=1) + rng.random((8, 12)) * 0.02
    return chroma.astype(np.float32)


def test_the_rule_allows_as_recorded_one_two_and_three_only_without_singing():
    assert [vocal_safe_shift(n) for n in range(7)] == [True, True, True, False, False, False, False]
    assert [vocal_safe_shift(n, vocal_free=True) for n in range(7)] == [
        True, True, True, True, False, False, False
    ]
    assert vocal_safe_shift(-2) and not vocal_safe_shift(-3)
    assert vocal_safe_shift(9, vocal_free=True)
    assert SUNG_SAFE == allowed_shifts(False) == {0, 1, 2, 10, 11}
    assert QUIET_SAFE == {0, 1, 2, 3, 9, 10, 11}


def test_quiet_bars_come_from_lyrics_and_unknown_counts_as_sung():
    song = _song(1, np.ones((16, 12), dtype=np.float32))  # bars every 2 s, 32 s of song
    assert not quiet_bars(song).any()  # no lyrics: unknown
    song.vocals_known, song.instrumental = True, True
    assert quiet_bars(song).all()
    song.instrumental = False
    song.lines = [Line(4.0, 9.5, "first line"), Line(20.0, 22.0, "second line")]
    quiet = quiet_bars(song)
    assert list(np.flatnonzero(~quiet)) == [2, 3, 4, 10]
    assert list(window_quiet(quiet, [0, 5, 11, 12], bars=4)) == [False, True, True, True]
    assert not window_quiet(quiet, [14], bars=4)[0]  # runs off the end


def test_the_desktop_search_never_picks_a_big_move_when_an_allowed_one_scores():
    a = _with_run(4, 0, seed=1)
    only_far = _with_run(10, 5, seed=2)
    assert harmonic_sequence(a, only_far) is None
    near = _with_run(10, 2, seed=2)
    match = harmonic_sequence(a, near)
    assert match is not None and (match["a_bar"], match["b_bar"], match["transpose"]) == (4, 10, 2)
    assert VOCAL_FREE not in match


def test_three_semitones_only_onto_bars_known_to_have_no_singing():
    a = _with_run(4, 0, seed=1)
    three = _with_run(10, 3, seed=2)
    assert harmonic_sequence(a, three) is None
    sung_there = np.ones(len(three), dtype=bool)
    sung_there[12] = False
    assert harmonic_sequence(a, three, b_quiet=sung_there) is None
    match = harmonic_sequence(a, three, b_quiet=np.ones(len(three), dtype=bool))
    assert match is not None and match["transpose"] == 3 and match[VOCAL_FREE] is True


def test_the_account_sweep_finds_what_the_desktop_finds_with_lyrics_in_play():
    """`links_against` and `audio_links` apply the rule the same way, quiet bars included."""
    songs = []
    for number, (at, shift, words) in enumerate(
        [(4, 0, None), (10, 3, "instrumental"), (12, 3, "sung"), (6, 5, None), (8, 1, "sung")],
        start=1,
    ):
        song = _song(number, _with_run(at, shift, seed=number))
        song.artist = f"Artist {number}"
        if words == "instrumental":
            song.vocals_known = song.instrumental = True
        elif words == "sung":
            song.vocals_known = True
            song.lines = [Line(0.5, 79.0, "a line held all the way through")]
        songs.append(song)
    sheets = [sheet(song) for song in songs]
    by_id = {song.id: song for song in songs}
    found = {}
    for index, one in enumerate(sheets):
        for a, b, links in links_against(one, sheets[:index], cousins=False):
            found[(a, b)] = [row for row in links if row[2] == "harmonic_sequence_candidate"]
    for (a, b), links in found.items():
        want: list[tuple] = []
        audio_links([by_id[a], by_id[b]], 2, lambda *row, into=want: into.append(row), seed=0)
        want = [row for row in want if row[2] == "harmonic_sequence_candidate"]
        assert [(row[3]["transpose"], row[3].get(VOCAL_FREE)) for row in links] == [
            (row[3]["transpose"], row[3].get(VOCAL_FREE)) for row in want
        ], (a, b)
    # 3 semitones onto the instrumental song: found, and said so; onto the sung one: not found
    assert [(row[3]["transpose"], row[3][VOCAL_FREE]) for row in found[(1, 2)]] == [(3, True)]
    assert found[(1, 3)] == []
    assert found[(1, 4)] == []  # 5 semitones: never
    assert [row[3]["transpose"] for row in found[(1, 5)]] == [1]
    kept = best_links(sheets[4], sheets[:4], most=25)
    assert all(row[3]["transpose"] in SUNG_SAFE | {3, 9} for row in kept)


def _row(number: int, transpose: int, status: str = "new", **extra) -> dict:
    return {
        "id": number, "song_a": 1, "song_b": number + 1, "kind": "harmonic_sequence_candidate",
        "score": 0.97, "status": status, "artist_a": "Artist 1", "title_a": "One",
        "artist_b": f"Artist {number + 1}", "title_b": f"Song {number + 1}",
        "payload": {"transpose": transpose, "similarity": 0.97, "a_bar": 8, "b_bar": 8, **extra},
    }


def test_the_listing_offers_only_allowed_moves_and_keeps_every_answer():
    rows = [
        _row(1, 5), _row(2, 3), _row(3, 3, **{VOCAL_FREE: True}), _row(4, 0), _row(5, 10),
        _row(6, 6, "approved"), _row(7, 4, "rejected"),
    ]
    facts = {1: (120.0, "8A"), 2: (124.0, "9A"), 5: (None, "3B")}
    listed = listed_rows(rows, 40, facts)
    # as recorded first, then the smaller move; every row names song 1, so best first after that
    assert [row["id"] for row in listed] == [4, 5, 3, 6, 7]
    waiting = [row for row in listed if row["status"] == "new"]
    assert {row["id"] for row in waiting} == {3, 4, 5}
    assert waiting[0]["payload"]["semitones"] == 0
    assert waiting[0]["payload"]["camelot_a"] == "8A" and waiting[0]["payload"]["bpm_a"] == 120.0
    with_five = next(row for row in listed if row["song_b"] == 5)
    assert with_five["payload"]["camelot_b"] == "3B" and "bpm_b" not in with_five["payload"]
    # rows an earlier sweep found with a big move are answered as heard, never hidden
    assert {row["id"] for row in listed if row["status"] != "new"} == {6, 7}
    assert [row["id"] for row in rank_discovery_rows(rows[:3], vocal_safe_only=True)] == [3]
