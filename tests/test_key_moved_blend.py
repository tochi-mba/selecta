"""The key-moved blend (`cloud.key_moved_blend`; planner_core/recipes/key_move.py,
render.script.KeyMove, planner_core/chord_answers.py).

First the render, on a synthetic tone with clicks (no song files): the incoming song's pitch moves
by the semitones asked, its clicks stay where they were (the tempo is untouched), the clip is as
long as without the move, and from the step back on it is the unmoved render sample for sample.
Then the script's JSON and cache key, the chooser (offered only for a pair the member confirmed
that has to move, weighed on the moved key, with the same head start and reasons that say the
move; with the flag off exactly as before), and the hosted path: the seam context carries the
move only with the flag, the worker moves B only when the context says so, and the clip's record
and answer say what it did.
"""

# ruff: noqa: F811  (the route tests take the `cloud` fixture imported below)
from __future__ import annotations

import dataclasses
import json
from types import SimpleNamespace

import numpy as np
import pytest
from brain_helpers import sha_for, song_info
from test_cloud_brain_mixes import _workspace
from test_cloud_brain_routes import cloud  # noqa: F401

from selecta import flags
from selecta.analysis.key import camelot_distance, camelot_moved
from selecta.config import SAMPLE_RATE
from selecta.engine_store.schema import seam_book
from selecta.persistence import transaction
from selecta.planner_core.choose import (
    DEFAULT_GATES,
    _score,
    enumerate_candidates,
    folded_gap,
    tempo_gap,
)
from selecta.planner_core.chord_answers import (
    CONFIRMED,
    KEY_FLAG,
    LINED_UP_BONUS,
    Lined,
    moved_words,
)
from selecta.planner_core.repair import Option
from selecta.render.cache_key import seam_cache_key
from selecta.render.engine import render
from selecta.render.script import Curve, KeyMove, Part, TransitionScript, Warp
from selecta.render.script_json import from_dict, to_dict
from selecta.render.sources import SongFacts

MOVED = {"a_bar": 32, "b_bar": 8, "bars": 8, "transpose": 5}
TONE = 440.0
SECONDS = 12.0
CLICKS = np.arange(10.25, 22.0, 0.5)  # song seconds of B's clicks: one every half second


# --- the render ----------------------------------------------------------------------------------


class _Arrays:
    """A resolver over audio in memory, by song id."""

    def __init__(self, songs: dict[int, np.ndarray]):
        self.songs = songs

    def resolve(self, ref, _local_path):
        return self.songs[ref.song]


def _song_b() -> np.ndarray:
    """30 s of a quiet 440 Hz tone with a short noise click every half second."""
    count = int(30 * SAMPLE_RATE)
    times = np.arange(count) / SAMPLE_RATE
    mono = 0.15 * np.sin(2 * np.pi * TONE * times)
    burst = int(0.01 * SAMPLE_RATE)
    rng = np.random.default_rng(7)
    shape = np.exp(-np.arange(burst) / (0.002 * SAMPLE_RATE))
    for at in CLICKS:
        start = int(round(at * SAMPLE_RATE))
        mono[start : start + burst] += 0.3 * rng.standard_normal(burst) * shape
    return np.stack((mono, mono), axis=1).astype(np.float32)


def _script(key_move: KeyMove | None) -> TransitionScript:
    """A silent A and B from its 10th second, both as recorded in time, B moved until `back`."""
    a = Part(song=SongFacts(1, 0.0), warp=Warp.identity(0.0, 0.0, SECONDS))
    b = Part(song=SongFacts(2, 0.0), warp=Warp.identity(0.0, 10.0, SECONDS),
             gain=Curve.constant(1.0), key_move=key_move)
    return TransitionScript("bass_swap_blend", SECONDS, a, b, (0.0, 6.0))


def _rendered(key_move: KeyMove | None):
    songs = {1: np.zeros((int(30 * SAMPLE_RATE), 2), dtype=np.float32), 2: _song_b()}
    return render(_script(key_move), resolver=_Arrays(songs))


def _pitch(audio: np.ndarray, start: float, end: float) -> float:
    """The loudest frequency between two clip seconds, to a tenth of a hertz."""
    mono = audio[int(start * SAMPLE_RATE) : int(end * SAMPLE_RATE)].mean(axis=1)
    padded = np.zeros(SAMPLE_RATE * 10)
    padded[: mono.size] = mono * np.hanning(mono.size)
    spectrum = np.abs(np.fft.rfft(padded))
    return float(np.argmax(spectrum) * SAMPLE_RATE / padded.size)


def _click_lag(moved: np.ndarray, plain: np.ndarray, at: float) -> float:
    """How far the moved click near clip second `at` landed from the unmoved one, in seconds."""
    from selecta.render import dsp

    window = (int((at - 0.05) * SAMPLE_RATE), int((at + 0.05) * SAMPLE_RATE))
    peaks = []
    for audio in (moved, plain):
        high = dsp.zero_phase_highpass(audio[window[0] : window[1]], 3000.0).mean(axis=1)
        peaks.append(int(np.argmax(np.abs(high))))
    return (peaks[0] - peaks[1]) / SAMPLE_RATE


@pytest.mark.parametrize("semitones", [5, -2])
def test_the_moved_song_changes_key_and_keeps_its_time_and_length(semitones):
    back = 8.0
    plain = _rendered(None)
    moved = _rendered(KeyMove(float(semitones), back))
    # the same length, to the sample
    assert moved.audio.shape == plain.audio.shape == (int(round(SECONDS * SAMPLE_RATE)), 2)
    # moved by the semitones asked while it plays under A, its own key once it is back
    want = TONE * 2 ** (semitones / 12)
    assert _pitch(moved.b_dry, 1.0, 7.5) == pytest.approx(want, rel=0.01)
    assert _pitch(plain.b_dry, 1.0, 7.5) == pytest.approx(TONE, rel=0.005)
    assert _pitch(moved.b_dry, 8.2, 11.8) == pytest.approx(TONE, rel=0.005)
    # the tempo is untouched: every click lands where it does unmoved
    for click in CLICKS - 10.0:
        if 1.0 <= click <= 7.5:
            assert abs(_click_lag(moved.audio, plain.audio, float(click))) <= 0.006, click
    # from the step back on, the unmoved render exactly (the clip joins B's own file)
    after = int(np.ceil(back * SAMPLE_RATE))
    assert np.array_equal(moved.audio[after:], plain.audio[after:])
    assert not np.allclose(moved.audio[SAMPLE_RATE : 7 * SAMPLE_RATE],
                           plain.audio[SAMPLE_RATE : 7 * SAMPLE_RATE], atol=1e-3)


def test_a_moved_part_has_a_json_form_and_a_cache_key_of_its_own():
    plain, moved = _script(None), _script(KeyMove(5.0, 8.0))
    assert "key_move" not in to_dict(plain)["b"]
    data = to_dict(moved)
    assert data["b"]["key_move"] == {"semitones": 5.0, "back": 8.0, "fade": 0.04}
    assert "key_move" not in data["a"]
    assert from_dict(json.loads(json.dumps(data))).b.key_move == KeyMove(5.0, 8.0, 0.04)
    assert from_dict(to_dict(plain)).b.key_move is None
    one, two = sha_for(1), sha_for(2)
    assert seam_cache_key(one, two, plain) == seam_cache_key(one, two, _script(None))
    assert seam_cache_key(one, two, plain) != seam_cache_key(one, two, moved)


# --- the chooser ---------------------------------------------------------------------------------


def _pair():
    return (song_info(1, 1, title="Song 1", artist="Artist 1", bpm=120.0),
            song_info(2, 2, title="Song 2", artist="Artist 2", bpm=121.0))


def _plain(options) -> list[tuple]:
    return [(o.recipe.name, o.exit_cue, o.entry_cue, o.bars, o.score, o.reasons) for o in options]


def test_a_confirmed_pair_that_has_to_move_gets_the_key_moved_blend_first():
    a, b = _pair()
    options = enumerate_candidates(a, b, chords=Lined(32, 8, 8, 5))
    first = options[0]
    # a blend over the shared bars, A leaving where they end and B's shared bars last in the
    # overlap: the shared bars alone, the very overlap the member heard B moved over, never a
    # longer one that would move B over bars they did not hear (T-20261204-7673)
    assert (first.exit_cue.bar, first.entry_cue.bar, first.bars) == (40, 8, 8)
    assert {o.bars for o in options if o.key_move} == {8}
    assert first.recipe.beatmatched and first.key_move == 5
    assert first.reasons[0] == f"{CONFIRMED} once Song 2 moves 5 semitones"
    assert first.reasons[-1] == moved_words(a, b, 5) == (
        "Song 2 plays 5 semitones higher while they overlap, "
        "then is back in its own key once Song 1 has gone")
    # every option between them says what the member said; only a blend over the shared bars
    # (A leaving where they end, B's shared bars last in the overlap) moves B
    assert all(o.reasons[0] == first.reasons[0] for o in options)
    on_the_chords = [(o.exit_cue.bar, o.entry_cue.bar + o.bars) for o in options if o.key_move]
    assert set(on_the_chords) == {(40, 16)} and all(o.key_move in (0, 5) for o in options)
    assert any(o.key_move == 0 for o in options)
    # the same head start as the blend on chords that line up as recorded, weighed on the moved key
    scored = _score(first.recipe, a, b, first.exit_cue, first.entry_cue, first.bars,
                    tempo_gap(a, b), folded_gap(a, b), DEFAULT_GATES, 5)
    assert scored is not None
    assert first.score == pytest.approx(scored.score + LINED_UP_BONUS)
    # the option says so for a player that can't move a key, and only that option
    assert Option.of(first).to_json()["key_move"] == 5
    assert Option.from_json(Option.of(first).to_json()) == Option.of(first)
    assert all(("key_move" in Option.of(o).to_json()) == bool(o.key_move) for o in options)
    # its recipe makes the script with B moved from its first sample until a downbeat after A
    script = first.recipe.make(a, b, first.exit_cue, first.entry_cue, first.bars)
    assert script.a.key_move is None and script.b.key_move.semitones == 5.0
    end = script.overlap[1]
    assert end - 1e-3 <= script.b.key_move.back <= script.duration - 0.03
    assert script.meta["key_move"]["words"] == first.reasons[-1]


def test_a_family_that_blends_longer_still_gets_the_overlap_the_member_heard():
    # dance blends 16 or 32 bars without smart routing, so no 8-bar blend of its own; the 8 bars
    # the member heard moved are still offered, for that blend alone
    a, b = (dataclasses.replace(song, family="dance") for song in _pair())
    with flags.bound({"planner.smart_routing": False}):
        plain = enumerate_candidates(a, b)
        options = enumerate_candidates(a, b, chords=Lined(32, 8, 8, 5))
    assert plain and all(o.bars != 8 for o in plain if o.recipe.beatmatched)
    eights = [o for o in options if o.recipe.beatmatched and o.bars == 8]
    assert eights
    assert all(o.key_move == 5 and (o.exit_cue.bar, o.entry_cue.bar) == (40, 8) for o in eights)
    assert all(o.key_move == 0 for o in options if o.bars != 8)


def test_the_move_is_weighed_on_the_key_it_will_sound_in():
    a, b = _pair()
    # B six semitones from A's key: five or more steps round the wheel, which no move may cross
    far = dataclasses.replace(b, camelot="3A")
    assert camelot_distance(a.camelot, far.camelot) >= DEFAULT_GATES.keys
    assert camelot_moved("3A", 6) == a.camelot == "9A"
    assert camelot_moved("1A", -5) == "2A" and camelot_moved("8B", 12) == "8B"
    # no blend crosses that gap; with smart routing on, the exits that leave no overlap to clash
    # (a cut, an echo, a brake: no tempo match, two bars or fewer) still may
    def blends(options):
        return [o for o in options if o.recipe.beatmatched or o.bars > 2]

    assert flags.on("planner.smart_routing")
    plain = enumerate_candidates(a, far)
    assert blends(plain) == [] and all(o.key_move == 0 for o in plain)
    with flags.bound({"planner.smart_routing": False}):
        assert enumerate_candidates(a, far) == []
    # moved to meet A, the blend on their shared bars is the one way to blend them
    options = enumerate_candidates(a, far, chords=Lined(32, 8, 8, 6))
    assert blends(options) and all(o.key_move == 6 for o in blends(options))
    assert {o.recipe.name for o in options if not o.key_move} == {o.recipe.name for o in plain}


def test_only_a_confirmed_pair_that_has_to_move_and_never_past_six_semitones():
    a, b = _pair()
    plain = enumerate_candidates(a, b)
    assert all(o.key_move == 0 for o in plain)
    assert all(o.key_move == 0 for o in enumerate_candidates(a, b, chords=Lined(32, 8, 8, 0)))
    # past six semitones (the audition never moves a song that far): the options as before
    too_far = enumerate_candidates(a, b, chords=Lined(32, 8, 8, 7))
    assert [one[:5] for one in _plain(too_far)] == [one[:5] for one in _plain(plain)]
    assert all(o.key_move == 0 for o in too_far)
    # a song that may not leave that early keeps the reason and loses the moved blend
    late = Lined(32, 8, 8, 5, overlap=False)
    assert all(o.key_move == 0 for o in enumerate_candidates(a, b, chords=late))


def test_with_the_flag_off_a_pair_that_has_to_move_is_exactly_as_before():
    a, b = _pair()
    plain = enumerate_candidates(a, b)
    with flags.bound({KEY_FLAG: False}):
        moved = enumerate_candidates(a, b, chords=Lined(32, 8, 8, 5))
    assert [(o.recipe, o.exit_cue, o.entry_cue, o.bars, o.score) for o in moved] == [
        (o.recipe, o.exit_cue, o.entry_cue, o.bars, o.score) for o in plain]
    assert all(o.reasons == (CONFIRMED, *was.reasons) and o.key_move == 0
               for o, was in zip(moved, plain, strict=True))


# --- the hosted path -----------------------------------------------------------------------------


@pytest.fixture
def studio(monkeypatch):
    """Render and audit replaced by stand-ins: every take passes."""
    import selecta.planner.choose as choose

    taken: list = []

    def fake_render(script, _cache):
        taken.append(script)
        return SimpleNamespace(script=script, seconds=10.0, audio=None)

    def audit(_rendered):
        return SimpleNamespace(passed=True, failures=[], checks=[])

    monkeypatch.setattr(choose, "render", fake_render)
    monkeypatch.setattr(choose, "audit", audit)
    return taken


def test_the_worker_moves_b_only_when_the_seams_context_says_so(studio):
    from selecta.workers import engine_core
    from selecta.workers.engine_handlers import _played

    a, b = _pair()
    take = engine_core.core_seam(a, b, chords=Lined(32, 8, 8, 5), key_move=True)
    moved = studio[-1]
    assert moved.b.key_move is not None and moved.b.key_move.semitones == 5.0
    assert take.move == "bass_swap_blend" and moved_words(a, b, 5) in take.why
    played = _played(moved)
    assert played["key_move"] == {"semitones": 5, "back": round(moved.b.key_move.back, 4),
                                  "words": moved_words(a, b, 5)}
    # the same bars without the context's word: the worker's own flag doesn't decide
    take = engine_core.core_seam(a, b, chords=Lined(32, 8, 8, 5))
    assert all(script.b.key_move is None for script in studio[1:])
    assert "key_move" not in _played(studio[-1])
    assert take.why.startswith(CONFIRMED) and "once" not in take.why.split(";")[0]


def test_the_clip_answer_says_what_the_move_did_and_reads_nothing_else():
    from selecta.hosted_pairs import _key_move

    words = "Song 2 plays 5 semitones higher while they overlap, then is back in its own key"
    assert _key_move({"semitones": 5, "back": 30.0, "words": words}) == {
        "semitones": 5, "words": words}
    for junk in (None, {}, {"semitones": 0, "words": words}, {"semitones": True, "words": words},
                 {"semitones": 5, "words": "  "}, {"semitones": 5.0, "words": words}, "5"):
        assert _key_move(junk) is None, junk


def _answer(engine, workspace: str, a: int, b: int, status: str, payload: dict) -> None:
    with transaction(engine, workspace) as connection:
        connection.execute(seam_book.insert().values(
            workspace_id=workspace, song_a=a, song_b=b, kind="harmonic_sequence_candidate",
            payload=json.dumps(payload), score=0.95, status=status,
        ))


def test_the_seam_context_carries_the_move_only_with_the_flag(cloud):
    from selecta.hosted_brain import pair_preferences, studio_context

    engine, ids = cloud["engine"], cloud["ids"]
    alice = _workspace(cloud)
    _answer(engine, alice, ids[0], ids[1], "approved", MOVED)
    one, two = sha_for(1), sha_for(2)
    moved = {"chords": [32, 8, 8, 5], "key_move": True}
    assert pair_preferences(engine, alice, [(one, two)]) == {(one, two): moved}
    # the other way round B moves the other way, and the cloud studio's seam carries the same
    assert pair_preferences(engine, alice, [(two, one)]) == {
        (two, one): {"chords": [8, 32, 8, -5], "key_move": True}}
    assert studio_context(engine, alice, one, two) == moved
    assert studio_context(engine, alice, one, sha_for(3)) is None
    flags.use(f"-{KEY_FLAG}")
    try:
        # the uploaded-music mix's seams as before, and nothing more for the cloud studio's
        assert pair_preferences(engine, alice, [(one, two)]) == {
            (one, two): {"chords": [32, 8, 8, 5]}}
        assert studio_context(engine, alice, one, two) is None
    finally:
        flags.use(None)
