"""The recap's name follows when the room ran (T-20261125-6260)."""

from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

from selecta.roomsocial import recap


def _at(hour: int, minute: int = 0, zone: str = "Europe/London") -> float:
    return dt.datetime(2026, 7, 4, hour, minute, tzinfo=ZoneInfo(zone)).timestamp()


def _built(start: float, end: float, timezone: str | None) -> dict:
    built = recap.build(name="Garden", started_at=start, ended_at=end, guests=4,
                        songs_played=10, requests_asked=0, requests_played=0, votes=0,
                        timezone=timezone)
    assert built is not None
    return built


def test_a_room_that_ran_in_daylight_is_the_party_in_numbers():
    built = _built(_at(13), _at(17, 30), "Europe/London")
    assert recap.title(built) == "The party in numbers"
    assert recap.lines(built)[0] == "Garden: the party in numbers"


def test_an_evening_or_overnight_room_stays_tonight_in_numbers():
    for start, end in ((_at(17), _at(19)), (_at(21), _at(23, 59)), (_at(5), _at(9))):
        built = _built(start, end, "Europe/London")
        assert "daytime" not in built
        assert recap.lines(built)[0] == "Garden: tonight in numbers"


def test_the_hours_are_the_hosts_own_and_an_unknown_zone_reads_as_utc():
    # 13:00 to 15:00 in New York is 18:00 to 20:00 in London
    start, end = _at(13, zone="America/New_York"), _at(15, zone="America/New_York")
    assert recap.daytime(start, end, "America/New_York")
    assert not recap.daytime(start, end, "Europe/London")
    assert recap.daytime(_at(12, zone="UTC"), _at(13, zone="UTC"), "Not/AZone")
    # an older recap kept before the name changed reads as it always did
    assert recap.title({"name": "Old"}) == "Tonight in numbers"
