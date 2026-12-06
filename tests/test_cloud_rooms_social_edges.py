# ruff: noqa: F811 -- imported pytest fixtures are intentionally requested by test arguments.
"""Room social edge cases the browser walk did not reach (T-20261125-304d).

Each case from the audit has a test here, or a note naming the test that already holds it:

- a host switching votes off while one is open: below;
- the room reaching its time limit (12 hours) mid-vote: below;
- two host devices pressing Let the room pick at once: the second open is refused under the
  room's row lock (`test_cloud_rooms_social.py::test_the_room_votes_and_the_winner_goes_to_the_
  planner_with_no_asker`, Refusal.ROUND_OPEN) and below with both presses on one open round;
- a guest in two tabs: one cookie is one guest, so a second tab's tap or vote is the same
  guest's: below;
- a phone with storage blocked keeping songs: `web/src/guest/social/keeps.test.ts` ("keeps for
  this visit and says so when storage is blocked");
- a winner whose file is gone: an unplayable leader is passed over for the next
  (`test_nobody_voting_or_the_leader_gone_and_calling_it_off`), and below the whole round with
  no playable song is void with no_song;
- the host skipping the song during a vote: below;
- 100 phones on one Wi-Fi address tapping hearts: the tap windows, below.
"""

from __future__ import annotations

import pytest
from test_cloud_rooms_fakes import HOST
from test_cloud_rooms_social import _pulse, _refused, engine, party  # noqa: F401

from selecta.persistence import transaction
from selecta.rooms import limits, reactions, rounds
from selecta.rooms.errors import Refusal


def test_votes_switched_off_mid_round_refuse_new_votes_and_the_round_still_closes(party, clock):
    rooms, opened, guests = party
    room_id = opened.room.id
    voting = rounds.open_round(rooms, HOST, room_id, [5, 6])
    rounds.cast(rooms, guests[0].guest_token, voting.id, 0)
    rooms.update_settings(HOST, room_id, {"rounds": False}, partial=True)
    _refused(Refusal.FEATURE_OFF, rounds.cast, rooms, guests[1].guest_token, voting.id, 0)
    clock.advance(120)
    closed = rounds.settle_due(rooms, HOST, room_id)
    # the round does not hang open for ever: it closes on its time like any other
    assert closed is not None and closed.status != rounds.rules.OPEN
    assert rounds.settle_due(rooms, HOST, room_id) is None


def test_the_room_ending_mid_vote_calls_the_vote_off_and_sends_no_winner(party, clock):
    rooms, opened, guests = party
    room_id = opened.room.id
    voting = rounds.open_round(rooms, HOST, room_id, [5, 6])
    for guest in guests[:3]:
        rounds.cast(rooms, guest.guest_token, voting.id, 1)
    sent_before = len(rooms.planner.submitted)
    rooms.end_room(HOST, room_id)  # the 12 hour limit ends a room the same way
    closed = rounds.settle_due(rooms, HOST, room_id)
    assert (closed.status, closed.outcome) == ("cancelled", "room_ended")
    assert closed.winner_song_id is None
    assert len(rooms.planner.submitted) == sent_before


def test_two_presses_of_let_the_room_pick_open_one_round(party):
    rooms, opened, _guests = party
    room_id = opened.room.id
    first = rounds.open_round(rooms, HOST, room_id, [5, 6])
    _refused(Refusal.ROUND_OPEN, rounds.open_round, rooms, HOST, room_id, [5, 6])
    room = rooms.current_room(HOST)
    with transaction(rooms.engine, HOST) as conn:
        assert rounds.open_round_of(conn, room).id == first.id


def test_a_guest_in_two_tabs_is_one_voter_and_one_heart(party):
    rooms, opened, guests = party
    room_id = opened.room.id
    tab = guests[0].guest_token  # the second tab carries the same room cookie
    voting = rounds.open_round(rooms, HOST, room_id, [5, 6])
    rounds.cast(rooms, tab, voting.id, 0)
    twice = rounds.cast(rooms, tab, voting.id, 1)
    assert [option.votes for option in twice.options] == [0, 1]
    play = _pulse(rooms, opened)["play"]["play_id"]
    reactions.react(rooms, tab, "love", play)
    assert reactions.react(rooms, tab, "love", play).loves == 1


def test_a_round_whose_songs_have_all_gone_is_void_with_no_song(party, clock):
    rooms, opened, guests = party
    room_id = opened.room.id
    voting = rounds.open_round(rooms, HOST, room_id, [5, 6])
    for guest in guests[:3]:
        rounds.cast(rooms, guest.guest_token, voting.id, 0)
    rooms.catalog.not_ready.update({5, 6})  # both files gone before the vote closed
    clock.advance(60)
    closed = rounds.settle_due(rooms, HOST, room_id)
    assert (closed.status, closed.winner_song_id) == ("void", None)
    assert closed.outcome == "no_song"


def test_the_host_skipping_the_song_during_a_vote_keeps_the_vote(party, clock):
    rooms, opened, guests = party
    room_id = opened.room.id
    voting = rounds.open_round(rooms, HOST, room_id, [5, 6])
    rounds.cast(rooms, guests[0].guest_token, voting.id, 0)
    before = _pulse(rooms, opened)["play"]["play_id"]
    rooms.now_playing.index += 1  # the host skipped to the next song
    after = _pulse(rooms, opened)
    assert after["play"]["play_id"] != before
    assert after["round"]["round_id"] == voting.id and after["round"]["state"] == "open"
    rounds.cast(rooms, guests[1].guest_token, voting.id, 0)
    rounds.cast(rooms, guests[2].guest_token, voting.id, 0)
    clock.advance(60)
    assert rounds.settle_due(rooms, HOST, room_id).winner_song_id == 5


@pytest.mark.parametrize("phones", [100])
def test_a_hundred_phones_on_one_address_can_each_tap_a_heart(phones):
    # every phone taps a heart when a song lands: one address, one room, one minute
    assert phones <= limits.TAP_PER_IP.limit and limits.TAP_PER_IP.seconds <= 60
    assert phones <= limits.TAP_PER_ROOM.limit
    # and each phone can tap again a few times (love, blend, a vote) within its own window
    assert limits.TAP_PER_GUEST.limit >= 3
