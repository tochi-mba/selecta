"""The Desktop's answers on Harmonic matches shape its own mixes
(`discover.harmonic_answers_shape_mixes`, T-20261130-1c6a).

A Yes kept in the library's `seam_book` reaches the memory every local mix is planned with
(`seams.SeamStore.remembered` through `engine_store.discovery.local_chord_answers`), and pulls the
two songs next to each other, saying why, as the account's answers do in Cloud. With the flag off
nothing is read.
"""

from __future__ import annotations

import json
import sqlite3

from test_harmonic_answers_shape_mixes import MOVED, _songs

from selecta import flags
from selecta.config import Settings
from selecta.engine_store.discovery import LOCAL_ANSWERS_FLAG, local_chord_answers
from selecta.planner_core.beam import plan_set
from selecta.planner_core.chord_answers import CONFIRMED
from selecta.seams import SeamStore


def _library(settings: Settings, *answers: tuple[int, int, str]) -> None:
    settings.home.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(settings.db_path) as conn:
        conn.execute(
            "CREATE TABLE seam_book (id INTEGER PRIMARY KEY, song_a INTEGER, song_b INTEGER, "
            "kind TEXT, payload TEXT, score REAL, status TEXT DEFAULT 'new')"
        )
        conn.executemany(
            "INSERT INTO seam_book (song_a, song_b, kind, payload, score, status) "
            "VALUES (?, ?, 'harmonic_sequence_candidate', ?, 0.97, ?)",
            [(a, b, json.dumps(MOVED), status) for a, b, status in answers],
        )
    conn.close()


def test_a_yes_on_this_computer_puts_the_two_songs_together_in_a_local_mix(tmp_path):
    settings = Settings(home=tmp_path / "home")
    _library(settings, (1, 4, "approved"), (1, 6, "new"))
    songs = _songs()
    before = [item.song.id for item in plan_set(songs, start_id=1, count=8)]
    assert before[1] != 4
    with flags.bound({LOCAL_ANSWERS_FLAG: True}):
        memory = SeamStore(settings).remembered(fresh=True)
        assert set(memory.chords_yes) == {(1, 4)}
        planned = plan_set(songs, start_id=1, count=8, memory=memory)
    assert [item.song.id for item in planned][1] == 4
    assert planned[1].reason == CONFIRMED
    assert sorted(item.song.id for item in planned) == sorted(before)


def test_with_the_flag_off_or_no_library_nothing_is_read(tmp_path):
    settings = Settings(home=tmp_path / "home")
    _library(settings, (1, 4, "approved"))
    with flags.bound({LOCAL_ANSWERS_FLAG: False}):
        assert local_chord_answers(settings) == []
        assert not SeamStore(settings).remembered(fresh=True).chords_yes
    with flags.bound({LOCAL_ANSWERS_FLAG: True}):
        assert local_chord_answers(Settings(home=tmp_path / "empty")) == []
        assert [row[:3] for row in local_chord_answers(settings)] == [(1, 4, "approved")]
