"""The Desktop's answers on Harmonic matches shape its own mixes
(`discover.harmonic_answers_shape_mixes`, T-20261130-1c6a).

A Yes kept in the library's `seam_book` reaches the memory every local mix is planned with
(`seams.SeamStore.remembered` through `engine_store.discovery.local_chord_answers`), and pulls the
two songs next to each other, saying why, as the account's answers do in Cloud. With the flag off
nothing is read.

The Desktop's seams follow them too (T-20261130-e533): the seam chooser is handed the bars the
member said yes to, so the blend on them plays first, with the incoming song moved to meet the
outgoing one where that is what lines them up (`discover.key_moved_blend`, which
`chord_answers.key_moves_on` answers to where no account's answers are bound).
"""

from __future__ import annotations

import json
import sqlite3
from types import SimpleNamespace

import pytest
from support.harmonic_answers_shape_mixes import AS_RECORDED, MOVED, _songs

from selecta import flags, seam_making
from selecta import seams as seams_module
from selecta.audit.checks import AuditReport
from selecta.config import Settings
from selecta.engine_store.discovery import LOCAL_ANSWERS_FLAG, local_chord_answers
from selecta.planner_core.beam import plan_set
from selecta.planner_core.choose import enumerate_candidates
from selecta.planner_core.chord_answers import (
    CONFIRMED,
    KEY_FLAG,
    LINED_UP,
    LOCAL_KEY_FLAG,
    Lined,
    key_moves_on,
    moved_words,
)
from selecta.seams import SeamRequest, SeamStore


def _library(settings: Settings, *answers: tuple[int, int, str], payload=MOVED) -> None:
    settings.home.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(settings.db_path) as conn:
        conn.execute(
            "CREATE TABLE seam_book (id INTEGER PRIMARY KEY, song_a INTEGER, song_b INTEGER, "
            "kind TEXT, payload TEXT, score REAL, status TEXT DEFAULT 'new')"
        )
        conn.executemany(
            "INSERT INTO seam_book (song_a, song_b, kind, payload, score, status) "
            "VALUES (?, ?, 'harmonic_sequence_candidate', ?, 0.97, ?)",
            [(a, b, json.dumps(payload), status) for a, b, status in answers],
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


@pytest.fixture
def studio(monkeypatch):
    """The Desktop's render and its checks replaced by stand-ins: every take passes."""
    taken: list = []

    def fake_render(script, _cache):
        taken.append(script)
        return SimpleNamespace(script=script, seconds=10.0, audio=None)

    monkeypatch.setattr(seam_making, "render", fake_render)
    monkeypatch.setattr(
        seam_making, "tighten_beats", lambda rendered, *_: (rendered, AuditReport())
    )
    return taken


def _desktop_seam(settings: Settings, move: str, answers: dict[str, bool]):
    a, b = _songs()[:2]
    with flags.bound({LOCAL_ANSWERS_FLAG: True, **answers}):
        store = SeamStore(settings)
        store.memory = store.remembered(fresh=True)
        return store._render_move(SeamRequest(1, 2, move), a, b), store.memory


def test_the_desktop_seam_plays_the_key_moved_blend_the_member_said_yes_to(tmp_path, studio):
    settings = Settings(home=tmp_path / "home")
    _library(settings, (1, 2, "approved"))
    a, b = _songs()[:2]
    lined = Lined(32, 8, 8, 5)
    first = enumerate_candidates(a, b, chords=lined)[0]  # the chooser's own pick, as in Cloud
    assert first.key_move == 5
    (rendered, report, why), memory = _desktop_seam(settings, first.recipe.name, {})
    assert memory.chords_line_up(1, 2) == lined and report.passed
    script = rendered.script
    # A leaves where the shared bars end, B's shared bars are the whole overlap, and only B moves:
    # from its first sample until a downbeat once A has gone, before the clip's last join
    assert (script.meta["exit_bar"], script.meta["entry_bar"], script.meta["placed_bars"]) == (
        first.exit_cue.bar, first.entry_cue.bar, first.bars) == (40, 8, 8)
    assert script.a.key_move is None and script.b.key_move.semitones == 5.0
    assert script.overlap[1] - 1e-3 <= script.b.key_move.back <= script.duration - 0.03
    # the very script the cloud studio's chooser makes for the pair
    made = first.recipe.make(a, b, first.exit_cue, first.entry_cue, first.bars)
    assert script.b.key_move == made.b.key_move and script.duration == made.duration
    assert why.split("; ")[0] == f"{CONFIRMED} once Song 2 moves 5 semitones"
    assert why.split("; ")[-1] == moved_words(a, b, 5)


def test_chords_that_line_up_as_recorded_get_their_blend_and_nothing_moves(tmp_path, studio):
    settings = Settings(home=tmp_path / "home")
    _library(settings, (1, 2, "approved"), payload=AS_RECORDED)
    a, b = _songs()[:2]
    first = enumerate_candidates(a, b, chords=Lined(32, 8, 8, 0))[0]
    (rendered, _report, why), _memory = _desktop_seam(settings, first.recipe.name, {})
    script = rendered.script
    assert script.meta["exit_bar"] == 40 and script.meta["entry_bar"] + script.meta[
        "placed_bars"] == 16
    assert script.a.key_move is None and script.b.key_move is None
    assert why.split("; ")[0] == CONFIRMED and why.split("; ")[-1] == LINED_UP


def test_without_the_desktop_flag_the_pair_gets_an_ordinary_hand_over(tmp_path, studio):
    settings = Settings(home=tmp_path / "home")
    _library(settings, (1, 2, "approved"))
    a, b = _songs()[:2]
    name = enumerate_candidates(a, b, chords=Lined(32, 8, 8, 5))[0].recipe.name
    plain = enumerate_candidates(a, b, name)[0]
    (rendered, _report, why), _memory = _desktop_seam(settings, name, {LOCAL_KEY_FLAG: False})
    script = rendered.script
    assert script.b.key_move is None
    assert (script.meta["exit_bar"], script.meta["entry_bar"], script.meta["placed_bars"]) == (
        plain.exit_cue.bar, plain.entry_cue.bar, plain.bars)
    assert why.split("; ")[0] == CONFIRMED  # what the member said is still told
    # and with no answers read, the seam is exactly as before
    (bare, _report, plain_why), _memory = _desktop_seam(
        settings, name, {LOCAL_ANSWERS_FLAG: False}
    )
    assert bare.script.b.key_move is None and plain_why == "; ".join(plain.reasons)


def test_the_key_move_answers_to_the_account_in_cloud_and_to_this_computer_s_flag_here():
    assert key_moves_on()
    with flags.bound({LOCAL_KEY_FLAG: False}):
        assert not key_moves_on()  # nothing of an account's bound: this computer's flag decides
        with flags.bound({KEY_FLAG: True, LOCAL_KEY_FLAG: False}):
            assert key_moves_on()  # an account's answers, as Cloud binds them for a request
    with flags.bound({KEY_FLAG: False}):
        assert not key_moves_on()


def test_the_clean_cut_the_desktop_falls_back_on_is_told_the_chords_too(tmp_path, monkeypatch):
    settings = Settings(home=tmp_path / "home")
    _library(settings, (1, 2, "approved"))
    a, b = _songs()[:2]
    told: list[tuple[str, Lined | None]] = []

    def cut(*args, **kwargs):
        told.append((args[2], kwargs.get("chords")))
        passed = SimpleNamespace(passed=True)
        return SimpleNamespace(rendered="cut", report=passed, candidate=SimpleNamespace(reasons=()))

    monkeypatch.setattr(seams_module, "choose_transition", cut)
    with flags.bound({LOCAL_ANSWERS_FLAG: True}):
        store = SeamStore(settings)
        store.memory = store.remembered(fresh=True)
        store._take = lambda *_args, **_kwargs: None  # not one move can be placed
        rendered, *_rest, fell_back = store._best_move(a, b, [])
        # a song that may not leave that early keeps the reason and loses the overlap
        store._best_move(a, b, [], leave_after=120.0)
    assert rendered == "cut" and fell_back
    assert told == [
        ("cut_on_one", Lined(32, 8, 8, 5)),
        ("cut_on_one", Lined(32, 8, 8, 5, overlap=False)),
    ]
