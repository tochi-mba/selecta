"""Shared fixtures for the Rooms for Business tests (ADR-0451). Holds no tests itself.

The content engine is planted through a checker injected into `ZoneRooms` (the content
service's `check` / `filter_allowed` shape), using the real `SongFacts` and `Decision`: blocked
songs, explicit songs and songs outside the zone's BPM range are refused.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
import sqlalchemy as sa

from selecta.authz.schema import audit_events
from selecta.business.access import BusinessActor
from selecta.business.access.directory import StaticDirectory, VenueRef, ZoneRef
from selecta.business.content.engine import Decision, SongFacts
from selecta.business.people.schema import business_activity
from selecta.business.rooms import settings
from selecta.business.rooms.errors import Refused
from selecta.business.rooms.schema import TABLES
from selecta.business.rooms.schema import business_zone_room_requests as requests_t
from selecta.business.rooms.service import ZoneRooms
from selecta.business.rooms.social_schema import TABLES as SOCIAL_TABLES
from selecta.persistence import make_engine, metadata, transaction
from support.clocks import Clock

PEPPER = b"business-rooms-test-pepper-0123456789"


ORG, WS = "org-1", "ws-1"


VENUE, BAR, TERRACE = "venue-1", "zone-bar", "zone-terrace"


OTHER_ORG, OTHER_VENUE, OTHER_ZONE = "org-2", "venue-2", "zone-other"


START = datetime(2026, 10, 19, 18, 0, tzinfo=ZoneInfo("Europe/London")).timestamp()  # Monday


class WeekHours:
    """Open 17:00 to 02:00 local (over midnight) every day but one closed weekday (Tuesday by
    default). `late_until` keeps it open past the close, like staying open late."""

    def __init__(self, tz: str = "Europe/London", opens: int = 17, closes: int = 2,
                 closed_weekday: int = 1) -> None:
        self.tz = ZoneInfo(tz)
        self.opens, self.closes, self.closed_weekday = opens, closes, closed_weekday
        self.late_until: datetime | None = None

    def _open_local(self, local: datetime) -> bool:
        if local.hour >= self.opens:
            return local.weekday() != self.closed_weekday
        if local.hour < self.closes:
            return (local - timedelta(days=1)).weekday() != self.closed_weekday
        return False

    def is_open(self, conn, zone_id, at: datetime) -> bool:
        if self.late_until is not None and at < self.late_until:
            return True
        return self._open_local(at.astimezone(self.tz))

    def next_open(self, conn, zone_id, at: datetime) -> datetime | None:
        if self.is_open(conn, zone_id, at):
            return at
        local = at.astimezone(self.tz)
        for days in range(8):
            day = (local + timedelta(days=days)).date()
            candidate = datetime(day.year, day.month, day.day, self.opens, tzinfo=self.tz)
            if candidate > local and candidate.weekday() != self.closed_weekday:
                return candidate
        return None


class AlwaysOpen:
    def is_open(self, conn, zone_id, at):
        return True

    def next_open(self, conn, zone_id, at):
        return at


class Songs:
    def __init__(self, songs: list[SongFacts]) -> None:
        self.songs = {s.song_id: s for s in songs}

    def facts(self, conn, workspace_id, song_ids):
        return {i: self.songs[i] for i in song_ids if i in self.songs}

    def search(self, conn, workspace_id, query, limit):
        q = query.lower()
        return [s for s in self.songs.values() if q in s.title.lower()][:limit]


class PlantedContent:
    """Refuses blocked ids, explicit songs and BPM outside `bpm_range`."""

    def __init__(self) -> None:
        self.blocked: set[str] = set()
        self.bpm_range = (60.0, 140.0)
        self.version = 1

    def check(self, conn, zone_id, song, at, *, directory):
        if song.song_id in self.blocked or song.never_play:
            return Decision(False, "blocklist", None, self.version)
        if song.explicit == "explicit":
            return Decision(False, "explicit", None, self.version)
        if song.bpm is not None and not self.bpm_range[0] <= song.bpm <= self.bpm_range[1]:
            return Decision(False, "bpm", None, self.version)
        return Decision(True, None, None, self.version)

    def filter_allowed(self, conn, zone_id, songs, at, *, directory):
        return [s for s in songs if self.check(conn, zone_id, s, at, directory=directory).allowed]


def library() -> list[SongFacts]:
    songs = [SongFacts(song_id=f"s{i}", title=f"Song {i}", artist=f"Artist {i}", bpm=120.0,
                       explicit="clean") for i in range(1, 60)]
    songs += [
        SongFacts(song_id="blocked", title="Song Blocked", artist="X", bpm=120.0),
        SongFacts(song_id="explicit", title="Song Explicit", artist="X", bpm=120.0,
                  explicit="explicit"),
        SongFacts(song_id="fast", title="Song Fast", artist="X", bpm=175.0),
    ]
    return songs


def directory() -> StaticDirectory:
    return StaticDirectory(
        venues=[VenueRef(VENUE, ORG, WS, "The Crown"),
                VenueRef(OTHER_VENUE, OTHER_ORG, "ws-2", "Elsewhere")],
        zones=[ZoneRef(BAR, VENUE, ORG, WS, "Bar"), ZoneRef(TERRACE, VENUE, ORG, WS, "Terrace"),
               ZoneRef(OTHER_ZONE, OTHER_VENUE, OTHER_ORG, "ws-2", "Lounge")],
    )


def manager() -> BusinessActor:
    return BusinessActor(kind="person", id="user-manager", organisation_id=ORG, workspace_id=WS,
                         venue_roles={VENUE: "venue_manager"}, display_name="Maya")


def staff() -> BusinessActor:
    return BusinessActor(kind="person", id="user-staff", organisation_id=ORG, workspace_id=WS,
                         venue_roles={VENUE: "staff"}, display_name="Sam")


def tablet() -> BusinessActor:
    return BusinessActor(kind="device", id="dev-tablet", organisation_id=ORG, workspace_id=WS,
                         device_id="dev-tablet", device_kind="shared_tablet",
                         device_venue_id=VENUE, display_name="Bar tablet")


def kiosk() -> BusinessActor:
    return BusinessActor(kind="device", id="dev-kiosk", organisation_id=ORG, workspace_id=WS,
                         device_id="dev-kiosk", device_kind="kiosk", device_venue_id=VENUE,
                         device_zone_id=BAR, display_name="Bar player")


class Flags:
    def __init__(self, off: set[str] | None = None) -> None:
        self.off = off or set()

    def __call__(self, flag_id: str) -> bool:
        return flag_id not in self.off


def rooms_sqlite(tmp_path):
    """A SQLite file holding just the rooms tables, disposed when the generator closes."""
    built = make_engine(f"sqlite:///{tmp_path / 'rooms.sqlite'}")
    # ADR-0488: a standing room's guest view also reads what the room does together
    metadata.create_all(built, tables=[*TABLES, *SOCIAL_TABLES, business_activity, audit_events])
    yield built
    built.dispose()


@pytest.fixture(name="engine")
def fixture_engine(tmp_path):
    yield from rooms_sqlite(tmp_path)


@pytest.fixture(name="clock")
def fixture_clock():
    return Clock(START)


@pytest.fixture(name="content")
def fixture_content():
    return PlantedContent()


@pytest.fixture(name="make")
def fixture_make(engine, clock, content):
    def build(**overrides) -> ZoneRooms:
        options = dict(directory=directory(), songs=Songs(library()), hours=AlwaysOpen(),
                       content=content, clock=clock, flag_on=Flags())
        options.update(overrides)
        return ZoneRooms(engine, PEPPER, **options)

    return build


def code_of(svc: ZoneRooms, zone_id: str = BAR) -> str:
    with transaction(svc.engine) as conn:
        row = svc.ensure_room(conn, svc.directory.zone(conn, zone_id))
        return svc.code_of(row)


def seen(svc: ZoneRooms, actor: BusinessActor | None = None, zone_id: str = BAR) -> list:
    with transaction(svc.engine) as conn:
        return svc.queue(conn, actor or staff(), zone_id)


def configure(svc: ZoneRooms, changes: dict, zone_id: str = BAR) -> dict:
    with transaction(svc.engine) as conn:
        return svc.update_settings(conn, manager(), zone_id, changes)


def activity_kinds(engine) -> list[str]:
    with engine.connect() as conn:
        return list(conn.execute(sa.select(business_activity.c.kind)).scalars())


def audit_actions(engine) -> list[str]:
    with engine.connect() as conn:
        return list(conn.execute(sa.select(audit_events.c.action)).scalars())


FORBIDDEN = ("Maya", "Sam", "Bar tablet", "dev-", "billing", "licence", "device", "user-")


IP = "203.0.113.7"


LONDON = ZoneInfo("Europe/London")


def ask(svc, guest, song_id, **extra):
    return svc.place(guest.token, song_id, **extra)


def joined(svc, zone_id=BAR, ip=IP):
    return svc.join(code_of(svc, zone_id), ip)


def staffed(svc):
    """Staff open the queue, so the room isn't 'paused for now'."""
    seen(svc)


def state_of(svc, token):
    return svc.guest_state(token)


def status_of(svc, request_id):
    with svc.engine.connect() as conn:
        return conn.execute(sa.select(requests_t.c.status).where(
            requests_t.c.id == request_id)).scalar_one()


# ---- checks the named ADR-0454 tests share with test_business_rooms_requests.py

def check_an_unanswered_request_expires_after_twenty_minutes(make, clock):
    svc = make()
    staffed(svc)
    request_id = ask(svc, joined(svc), "s1")["request_id"]
    clock.advance(19 * 60)
    staffed(svc)
    assert status_of(svc, request_id) == "sent"
    clock.advance(2 * 60)
    staffed(svc)
    assert status_of(svc, request_id) == "expired"


def check_requests_pause_when_no_staff_device_was_seen_for_ten_minutes(make, clock):
    svc = make()
    guest = joined(svc)
    assert svc.guest_state(guest.token)["text"] == settings.TEXT_PAUSED
    staffed(svc)
    assert svc.guest_state(guest.token)["state"] == "open"
    clock.advance(settings.STAFF_ABSENT_S + 1)
    assert svc.guest_state(guest.token)["text"] == settings.TEXT_PAUSED
    configure(svc, {"mode": settings.AUTO_ACCEPT})
    assert svc.guest_state(guest.token)["state"] == "open"  # nobody needs to approve


def check_a_refused_song_is_refused_when_placed_and_withdrawn_when_its_slot_comes(make, content):
    svc = make()
    staffed(svc)
    guest = joined(svc)
    with pytest.raises(Refused) as refused:
        ask(svc, guest, "explicit")
    assert refused.value.message == settings.TEXT_DOESNT_FIT
    request_id = ask(svc, guest, "s1")["request_id"]
    with transaction(svc.engine) as conn:
        svc.decide(conn, staff(), BAR, request_id, "approve")
    content.blocked.add("s1")  # the rules changed after approval
    assert svc.slot_up(BAR) is None
    assert status_of(svc, request_id) == "withdrawn"
    mine = svc.guest_state(guest.token)["my_requests"][0]
    assert mine["text"] == settings.TEXT_DOESNT_FIT


def check_five_hundred_guests_join_from_the_venue_network(make):
    svc = make(plan_guest_max=lambda conn, org: 600)  # a plan that allows 500 at once
    with transaction(svc.engine) as conn:
        svc.record_kiosk_address(conn, BAR, IP)
    code = code_of(svc)
    configure(svc, {"limits": {"guests_at_once": 500}})
    tokens = {svc.join(code, IP).token for _ in range(500)}
    assert len(tokens) == 500
    elsewhere = make()
    for _ in range(10):
        elsewhere.join(code_of(elsewhere, TERRACE), "192.0.2.50")
    with pytest.raises(Refused) as limited:
        elsewhere.join(code_of(elsewhere, TERRACE), "192.0.2.50")
    assert limited.value.status == 429


def check_code_guessing_on_the_venue_network_locks_the_visitor_not_the_venue(make, engine):
    svc = make()
    with transaction(svc.engine) as conn:
        svc.record_kiosk_address(conn, BAR, IP)
    visitor = None
    for _ in range(12):
        try:
            svc.join("ZZZZZZZZ", IP, visitor=visitor)
        except Refused as error:
            visitor = visitor or error.visitor
    with pytest.raises(Refused) as locked:
        svc.join(code_of(svc), IP, visitor=visitor)
    assert locked.value.status == 429
    assert svc.join(code_of(svc), IP).token  # everyone else on the Wi-Fi still joins
    assert "rooms.code_guessing" in activity_kinds(engine)


def check_guest_payloads_carry_no_staff_device_billing_or_licence_words(make):
    svc = make(flag_on=Flags())
    staffed(svc)
    guest = joined(svc)
    request_id = ask(svc, guest, "s1")["request_id"]
    with transaction(svc.engine) as conn:
        svc.decide(conn, tablet(), BAR, request_id, "approve")
    payloads = [svc.guest_state(guest.token), svc.search(guest.token, "Song")]
    text = json.dumps(payloads)
    for word in FORBIDDEN:
        assert word not in text, word
    branding = payloads[0]["branding"]
    assert branding["footer"] == "Powered by SelectaDJ" and branding["zone_name"] == "Bar"


# ---- checks the named ADR-0454 tests share with test_business_rooms_week.py

def check_overnight_close_is_open_after_midnight_and_closed_at_two(make, clock):
    # Wednesday at 01:30 belongs to Tuesday's overnight opening. Make Tuesday
    # an opening day in this test; the default fixture intentionally closes Tuesdays.
    hours = WeekHours(closed_weekday=0)
    svc = make(hours=hours)
    token = svc.join(code_of(svc), "10.0.0.2").token
    for day, hour, minute in (
        (20, 23, 59),  # Tuesday night
        (21, 0, 0),    # Wednesday midnight
        (21, 1, 30),   # the reported regression
        (21, 1, 59),   # just before the scheduled close
    ):
        clock.now = datetime(2026, 10, day, hour, minute, tzinfo=LONDON).timestamp()
        seen(svc)  # staff must still be present for staff-approved requests
        assert state_of(svc, token)["state"] == "open", (day, hour, minute)
    for hour, minute in ((2, 0), (2, 30)):
        clock.now = datetime(2026, 10, 21, hour, minute, tzinfo=LONDON).timestamp()
        shown = state_of(svc, token)
        assert shown["state"] == "closed"
        assert shown["text"] == "Requests open at 17:00"
