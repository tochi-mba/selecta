"""Only the round that answers reaches the person (`cloud_turns.Round`), and the Apply card
warns before Apply when added songs would land in front of the song playing now."""

from __future__ import annotations

import asyncio

import pytest

from selecta.lucy import cloud_actions_preview
from selecta.lucy.cloud_turns import Round, Stopped


class Reply:
    def __init__(self, stopped: bool = False) -> None:
        self.said, self._stopped = "", stopped

    def stopped(self) -> bool:
        return self._stopped

    def text(self) -> str:
        return self.said

    async def write(self, text: str) -> None:
        self.said += text


def test_words_beside_a_plan_never_reach_the_reply_and_answers_are_joined():
    reply = Reply()

    async def turn() -> None:
        working = Round(reply)
        await working.write('Try "family" field.')
        working.dropped()
        answer = Round(reply)
        await answer.write("I've proposed 12 dance songs.")
        await answer.answer()
        more = Round(reply)
        await more.write("Press Apply to use them.")
        await more.answer()

    asyncio.run(turn())
    assert reply.said == "I've proposed 12 dance songs.\n\nPress Apply to use them."


def test_stop_is_heard_while_a_round_is_held():
    with pytest.raises(Stopped):
        asyncio.run(Round(Reply(stopped=True)).write("x"))


def test_the_card_counts_new_songs_in_front_of_the_song_playing_now():
    old = [1, 2, 3]
    # the incident: twelve songs at position 2, in front of song 2 that plays
    assert cloud_actions_preview._in_front(old, [1, *range(10, 22), 2, 3], 1) == 12
    assert cloud_actions_preview._in_front(old, [1, 2, *range(10, 22), 3], 1) == 0
    assert cloud_actions_preview._in_front(old, [9, 1, 2, 3], None) == 0
    assert cloud_actions_preview._in_front(old, [1, 3], 1) == 0  # it left the mix
