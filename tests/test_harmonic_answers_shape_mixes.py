"""A member's answers on Harmonic matches shape the account's mixes
(`cloud.harmonic_answers_shape_mixes`; planner_core/chord_answers.py, cloud_brain/chord_answers.py).

The planner first, over the planning tests' eight synthetic songs (numbers only, no audio): a Yes
puts the two songs next to each other and says why, a No pulls two same-key songs apart, the
transition chooser offers and leads with the blend on chords that line up as recorded (and only
those), and with no answers everything is exactly as before. Then the Cloud routes: Alice's
answers reach her planning answers and the uploaded-music seam context, Bob's stay his, and with
the flag off an answer changes nothing.
"""

# ruff: noqa: F811  (the route tests take the `cloud` fixture imported below)
from __future__ import annotations

import json

import pytest
from brain_helpers import sha_for, song_info
from test_cloud_brain_mixes import _workspace
from test_cloud_brain_routes import ALICE, BOB, _auth, cloud  # noqa: F401

from selecta import flags
from selecta.engine_store import EngineStore
from selecta.engine_store.schema import seam_book
from selecta.persistence import transaction
from selecta.planner_core.beam import _quick_score, plan_set, rank_candidates
from selecta.planner_core.choose import enumerate_candidates
from selecta.planner_core.chord_answers import (
    CONFIRMED,
    KEY_FLAG,
    LINED_UP,
    Lined,
    leaving_after,
    lined_from,
)
from selecta.planner_core.memory import SeamMemory

TEMPOS = (120.0, 121.0, 119.0, 122.0, 120.5, 118.5, 121.5, 120.0)
# song 1's shared bars end at bar 40 (80 s in, an "after chorus" line); song 2's start at bar 8
AS_RECORDED = {"a_bar": 32, "b_bar": 8, "bars": 8, "transpose": 0}
MOVED = {"a_bar": 32, "b_bar": 8, "bars": 8, "transpose": 5}


def _songs():
    return [
        song_info(number, seed, title=f"Song {seed}", artist=f"Artist {seed}", bpm=bpm)
        for number, (seed, bpm) in enumerate(zip(range(1, 9), TEMPOS, strict=True), start=1)
    ]


def _answered(*answers) -> SeamMemory:
    memory = SeamMemory()
    memory.learn_chord_answers(answers)
    return memory


def _next_to(order: list[int], a: int, b: int) -> bool:
    return any({x, y} == {a, b} for x, y in zip(order, order[1:], strict=False))


@pytest.mark.parametrize("other", [3, 4, 6])
def test_a_yes_puts_the_two_songs_next_to_each_other_and_says_why(other):
    # songs that don't already follow song 1: with today's planner rules song 5 does, unasked
    songs = _songs()
    before = [item.song.id for item in plan_set(songs, start_id=1, count=8)]
    assert before[1] != other
    planned = plan_set(songs, start_id=1, count=8,
                       memory=_answered((1, other, "approved", MOVED)))
    assert [item.song.id for item in planned][1] == other
    assert planned[1].reason == CONFIRMED
    # only among the songs chosen for the mix: nothing joins it
    assert sorted(item.song.id for item in planned) == sorted(before)


def test_a_yes_either_way_round_and_the_newer_link_stands():
    memory = _answered((1, 5, "approved", MOVED), (5, 1, "rejected", MOVED))
    assert memory.chords_pull(5, 1) == memory.chords_pull(1, 5) == 0.0
    assert not memory.keys_count(1, 5)
    memory.learn_chord_answers([(1, 5, "approved", AS_RECORDED)])
    assert memory.chords_pull(5, 1) == 1.0 and memory.keys_count(5, 1)
    # the bars the other way round: song 5 leaves on its own shared bars into song 1's
    assert memory.chords_line_up(1, 5) == Lined(32, 8, 8, 0)
    assert memory.chords_line_up(5, 1) == Lined(8, 32, 8, 0)
    assert lined_from({**MOVED, "transpose": 7}, outgoing_is_a=False) == Lined(8, 32, 8, 5)
    assert memory.chords_line_up(1, 2) is None


def test_a_no_takes_away_what_their_keys_earned_and_pulls_same_key_songs_apart():
    songs = _songs()
    seven, eight = songs[6], songs[7]
    assert seven.camelot == eight.camelot == "8A"
    before = [item.song.id for item in plan_set(songs, start_id=1, count=8)]
    assert _next_to(before, 7, 8)
    memory = _answered((7, 8, "rejected", AS_RECORDED))
    after = [item.song.id for item in plan_set(songs, start_id=1, count=8, memory=memory)]
    assert not _next_to(after, 7, 8)
    # exactly the keys' share of the quick score (same key: the whole 0.2), nothing else
    span = (0.0, 1.0)
    kept = _quick_score(seven, eight, 0.9, span, None, set())
    lost = _quick_score(seven, eight, 0.9, span, None, set(), keys_count=False)
    assert kept - lost == pytest.approx(0.2)
    # and a suggestion never offers their keys as the reason
    why = {item.song.id: item.reason for item in rank_candidates(seven, None, songs, {7})}
    told = {item.song.id: item.reason for item in rank_candidates(seven, None, songs, {7},
                                                                  memory=memory)}
    assert "same key" in why[8] and "key" not in told[8]


def _plan(planned) -> list[tuple]:
    return [(item.song.id, item.transition, item.reason) for item in planned]


def _options(options) -> list[tuple]:
    return [(o.recipe.name, o.exit_cue, o.entry_cue, o.bars, o.score, o.reasons) for o in options]


def test_with_no_answers_every_choice_is_exactly_as_before():
    songs = _songs()
    plain = _plan(plan_set(songs, start_id=1, count=8, seed=3))
    assert _plan(plan_set(songs, start_id=1, count=8, seed=3, memory=SeamMemory())) == plain
    a, b = songs[0], songs[1]
    assert _options(enumerate_candidates(a, b, chords=None)) == _options(enumerate_candidates(a, b))
    ranked = [(item.song.id, item.score, item.reason)
              for item in rank_candidates(a, None, songs, {1}, memory=SeamMemory())]
    assert ranked == [(item.song.id, item.score, item.reason)
                      for item in rank_candidates(a, None, songs, {1})]


def test_the_blend_on_chords_that_line_up_as_recorded_is_offered_first():
    a, b = _songs()[:2]
    before = enumerate_candidates(a, b)
    first = enumerate_candidates(a, b, chords=Lined(32, 8, 8, 0))[0]
    # A leaves where the shared bars end and they are the overlap's last: the shared bars alone,
    # or (as recorded, nothing moved) twice as long, which smart routing weighs a little higher
    # into B's start. A key-moved blend is the shared bars alone (test_key_moved_blend.py).
    assert (first.exit_cue.bar, first.entry_cue.bar + first.bars) == (40, 16)
    assert first.bars in (8, 16)
    assert first.recipe.beatmatched
    assert first.reasons[0] == CONFIRMED and first.reasons[-1] == LINED_UP
    assert (before[0].exit_cue.bar, before[0].entry_cue.bar, before[0].bars) != (
        first.exit_cue.bar, first.entry_cue.bar, first.bars)
    # bars of their own: the cues read "shared chords into shared chords", said once
    made = enumerate_candidates(a, b, chords=Lined(30, 10, 8, 0))[0]
    assert (made.exit_cue.bar, made.entry_cue.bar) == (38, 10)
    assert made.reasons[:2] == (CONFIRMED, "shared chords into shared chords")
    assert LINED_UP not in made.reasons
    # never paired with the songs' own cues: every option on a made cue is the shared blend,
    # A leaving where the shared bars end and B's shared bars the overlap's last
    for option in enumerate_candidates(a, b, chords=Lined(30, 10, 8, 0)):
        if option.exit_cue.kind == "shared chords" or option.entry_cue.kind == "shared chords":
            assert (option.exit_cue.bar, option.entry_cue.bar + option.bars) == (38, 18)
            assert option.bars in (8, 16)


def test_chords_that_only_meet_once_moved_get_the_reason_and_no_blend():
    # without the key-moved blend (cloud.key_moved_blend, tests/test_key_moved_blend.py)
    a, b = _songs()[:2]
    before = enumerate_candidates(a, b)
    with flags.bound({KEY_FLAG: False}):
        moved = enumerate_candidates(a, b, chords=Lined(32, 8, 8, 5))
    assert [(o.recipe.name, o.exit_cue, o.entry_cue, o.bars, o.score) for o in moved] == [
        (o.recipe.name, o.exit_cue, o.entry_cue, o.bars, o.score) for o in before]
    assert all(o.reasons == (CONFIRMED, *was.reasons) for o, was in zip(moved, before, strict=True))


def test_a_song_that_may_not_leave_that_early_keeps_the_reason_and_loses_the_blend():
    a, b = _songs()[:2]
    lined = Lined(32, 8, 8, 0)
    assert leaving_after(lined, a, 60.0) == lined
    late = leaving_after(lined, a, 120.0)
    assert late is not None and not late.can_overlap
    assert all(o.reasons[0] == CONFIRMED and LINED_UP not in o.reasons
               for o in enumerate_candidates(a, b, chords=late))


def test_a_hosted_seam_reads_only_well_formed_bars():
    assert Lined.from_list(Lined(32, 8, 8, -5).as_list()) == Lined(32, 8, 8, -5)
    for junk in (None, "32,8,8,0", [32, 8, 8], [32, 8, 0, 0], [-1, 8, 8, 0], [32, 8, 8, 12],
                 [32.0, 8, 8, 0], [True, 8, 8, 0], {"a": 1}):
        assert Lined.from_list(junk) is None, junk


# The Cloud routes: Alice's eight songs (test_cloud_brain_routes' `cloud` fixture).


def _answer(engine, workspace: str, a: int, b: int, status: str, payload: dict) -> None:
    with transaction(engine, workspace) as connection:
        connection.execute(seam_book.insert().values(
            workspace_id=workspace, song_a=a, song_b=b, kind="harmonic_sequence_candidate",
            payload=json.dumps(payload), score=0.95, status=status,
        ))


def _bobs_songs(client) -> list[int]:
    songs = [{"content_sha256": f"{seed + 9000:064x}", "title": f"Bob {seed}",
              "artist": f"Bob's band {seed}", "duration_s": 200.0} for seed in (1, 2)]
    registered = client.post("/api/local-media/songs", headers=_auth(BOB), json={"songs": songs})
    assert registered.status_code == 200, registered.text
    return [answer["song_id"] for answer in registered.json()["songs"]]


def _order(client, ids: list[int]) -> dict:
    answer = client.post("/api/planning/order", headers=_auth(ALICE), json={
        "songs": ids, "idea": "pick", "count": 8, "start": ids[0], "seed": 7})
    assert answer.status_code == 200, answer.text
    return answer.json()


def _reasons(client, a: int, b: int) -> list[list[str]]:
    answer = client.post("/api/planning/candidates", headers=_auth(ALICE), json={"a": a, "b": b})
    assert answer.status_code == 200, answer.text
    return [option["reasons"] for option in answer.json()["options"]]


def test_alices_answers_shape_her_plans_and_bobs_stay_his(cloud):
    from selecta.cloud_brain import chord_answers
    from selecta.hosted_brain import pair_preferences

    client, engine, ids = cloud["client"], cloud["engine"], cloud["ids"]
    alice = _workspace(cloud)
    before = _order(client, ids)
    partner = next(song for song in ids[2:] if song != before["order"][1])
    _answer(engine, alice, ids[0], partner, "approved", AS_RECORDED)
    bob_songs = _bobs_songs(client)
    with engine.connect() as connection:
        bob = connection.exec_driver_sql(
            "SELECT workspace_id FROM local_songs WHERE id = ?", (bob_songs[0],)).scalar_one()
    _answer(engine, bob, *bob_songs, "approved", AS_RECORDED)
    _answer(engine, bob, *bob_songs, "rejected", MOVED)

    # each account's planner reads its own answers and nobody else's
    assert set(chord_answers.taught(SeamMemory(), EngineStore(engine, alice)).chords_yes) == {
        (ids[0], partner)}
    theirs = chord_answers.taught(SeamMemory(), EngineStore(engine, bob))
    assert not theirs.chords_yes and theirs.chords_no == {tuple(sorted(bob_songs))}

    after = _order(client, ids)
    assert after["order"][1] == partner
    assert after["steps"][0]["reason"] == CONFIRMED
    first = _reasons(client, ids[0], partner)[0]
    assert first[0] == CONFIRMED and first[-1] == LINED_UP
    assert all(CONFIRMED not in reasons for reasons in _reasons(client, ids[1], ids[2]))
    # the uploaded-music seam's chooser gets the shared bars, the right way round (song n of
    # the fixture is seed n + 1, and its file hash is that seed's)
    one, other = sha_for(1), sha_for(ids.index(partner) + 1)
    prefs = pair_preferences(engine, alice, [(one, other), (other, one)])
    assert prefs == {(one, other): {"chords": [32, 8, 8, 0]},
                     (other, one): {"chords": [8, 32, 8, 0]}}


def test_with_the_flag_off_an_answer_changes_nothing(cloud):
    from selecta.hosted_brain import pair_preferences

    client, engine, ids = cloud["client"], cloud["engine"], cloud["ids"]
    alice = _workspace(cloud)
    before = _order(client, ids)
    plain = _reasons(client, ids[0], ids[3])
    _answer(engine, alice, ids[0], ids[3], "approved", AS_RECORDED)
    _answer(engine, alice, ids[1], ids[2], "rejected", AS_RECORDED)
    flags.use("-cloud.harmonic_answers_shape_mixes")
    assert _order(client, ids) == before
    assert _reasons(client, ids[0], ids[3]) == plain
    assert pair_preferences(engine, alice, [(sha_for(1), sha_for(4))]) == {}
    flags.use(None)
    assert _reasons(client, ids[0], ids[3])[0][0] == CONFIRMED
