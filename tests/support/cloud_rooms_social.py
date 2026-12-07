"""Helpers that test_cloud_rooms_social.py shares with other test files.

They moved here so no test file imports another (T-20261207-43cf).
"""

from __future__ import annotations

import pytest

from selecta.rooms.api_social import Social
from selecta.rooms.errors import Refusal, RoomError
from selecta.rooms.host_features import HostFeatures
from selecta.rooms.ports import NowPlaying
from support.cloud_rooms_fakes import HOST, FakeNowPlaying, follow_clock, make_rooms


class Deck(FakeNowPlaying):
    """A now-playing source that says where in the mix the speaker is, as the session does."""

    def __init__(self, catalog) -> None:
        super().__init__()
        self.catalog = catalog
        self.index = 0
        self.state = "playing"
        self.offset = 2.0

    def now_playing(self, workspace_id: str) -> NowPlaying:
        song = self.catalog.songs[self.index + 1]
        return NowPlaying(song, (), self.state, "mix", self.index, self.offset)


@pytest.fixture(name="engine")
def fixture_engine(cloud_engine, clock, monkeypatch):
    follow_clock(monkeypatch, clock)
    return cloud_engine


@pytest.fixture(name="party")
def fixture_party(engine):
    rooms = make_rooms(engine)
    rooms.now_playing = Deck(rooms.catalog)
    # these rooms learn from their guests, which a host ticks (unticked by default, T-20261129-20f7)
    opened = rooms.open_room(HOST, "Party", {"learn_from_guests": True})
    guests = [rooms.join(opened.code, rooms.hash_ip(f"203.0.113.{n}")) for n in range(1, 5)]
    return rooms, opened, guests


def _refused(refusal: Refusal, call, *args, **kwargs) -> None:
    with pytest.raises(RoomError) as caught:
        call(*args, **kwargs)
    assert caught.value.refusal is refusal


def _pulse(rooms, opened) -> dict:
    """The pulse as a phone or a screen reads it, made fresh (no second-long cache)."""
    social = Social(lambda: rooms, HostFeatures(lambda: rooms.engine, None))
    return social.pulse(HOST, opened.room.id)
