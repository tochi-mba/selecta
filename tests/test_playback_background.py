"""devices.background_play: a speaker whose page is hidden (a locked phone, another app or tab
in front) says so with its heartbeat, so the session gives it a longer lease and remotes can tell
"in the background" from gone.

- A heartbeat that says background keeps the lease for BACKGROUND_LEASE_SECONDS, long enough for
  a hidden page whose timers wake once a minute; one that does not keeps the usual 20 seconds.
- The session payload says `speaker_background` only while the speaker's latest word says so.
- The route keeps the word only while the flag is on for the account.
- The devices list counts a hidden speaker with a live lease as online between its heartbeats.
"""

# ruff: noqa: F811 -- imported pytest fixtures are intentionally requested by test arguments.

from __future__ import annotations

import pytest
from cloud_party import ALICE, auth, party  # noqa: F401
from test_cloud_playback_fakes import USER, WORKSPACE, follow_clock

from selecta import flags
from selecta.local_media import api as local_media_api
from selecta.playback import api as playback_api
from selecta.playback import devices, session
from selecta.playback.model import (
    BACKGROUND_LEASE_SECONDS,
    LEASE_SECONDS,
    OutputReport,
    Position,
)
from selecta.playback.store import session_payload


@pytest.fixture
def engine(cloud_engine, clock, monkeypatch):
    follow_clock(monkeypatch, clock)
    return cloud_engine


@pytest.fixture
def phone(engine):
    return devices.register(engine, WORKSPACE, USER, name="Phone", kind="phone").device


def _beat(engine, device, *, background):
    return session.heartbeat(
        engine,
        WORKSPACE,
        device.id,
        Position(0, 1000, output=OutputReport("output_unverified"), background=background),
    )


def test_a_hidden_speaker_keeps_a_longer_lease_and_says_so(engine, clock, phone):
    session.take_over(engine, WORKSPACE, phone.id)
    beat = _beat(engine, phone, background=True)
    assert beat.session.lease_expires_at == pytest.approx(clock.now + BACKGROUND_LEASE_SECONDS)
    # a minute without a word (Chrome's hidden-page timers) is still a live, fresh speaker
    clock.advance(LEASE_SECONDS + 45)
    payload = session_payload(beat.session, clock.now)
    assert payload["state_confidence"] == "fresh"
    assert payload["speaker_background"] is True


def test_coming_back_returns_to_the_usual_lease_and_drops_the_mark(engine, clock, phone):
    session.take_over(engine, WORKSPACE, phone.id)
    _beat(engine, phone, background=True)
    back = _beat(engine, phone, background=False)
    assert back.session.lease_expires_at == pytest.approx(clock.now + LEASE_SECONDS)
    assert "speaker_background" not in session_payload(back.session, clock.now)


def test_a_heartbeat_that_says_nothing_is_as_before(engine, clock, phone):
    session.take_over(engine, WORKSPACE, phone.id)
    beat = _beat(engine, phone, background=None)
    assert beat.session.lease_expires_at == pytest.approx(clock.now + LEASE_SECONDS)
    stored = beat.session.speaker_output
    assert stored is not None and "background" not in stored.to_json()


def test_the_mark_outlives_the_lease_so_a_remote_can_say_where_it_went(engine, clock, phone):
    session.take_over(engine, WORKSPACE, phone.id)
    beat = _beat(engine, phone, background=True)
    clock.advance(BACKGROUND_LEASE_SECONDS + 1)
    payload = session_payload(beat.session, clock.now)
    assert payload["state_confidence"] == "uncertain"
    assert payload["speaker_background"] is True


def _hidden_beat(party, device):
    return party.client.post(
        "/api/playback/heartbeat",
        headers=auth(ALICE),
        json={
            "device_id": device,
            "song_index": 0,
            "offset_ms": 0,
            "state": "paused",
            "output_status": "output_unverified",
            "background": True,
        },
    )


def test_the_route_keeps_the_word_while_the_flag_is_on(party, clock, monkeypatch):
    follow_clock(monkeypatch, clock)
    speaker = party.speaker_on()
    answer = _hidden_beat(party, speaker).json()
    assert answer["session"]["lease_expires_at"] == pytest.approx(
        clock.now + BACKGROUND_LEASE_SECONDS
    )
    assert answer["session"]["speaker_background"] is True


def test_the_route_ignores_it_with_the_flag_off(party, clock, monkeypatch):
    follow_clock(monkeypatch, clock)
    speaker = party.speaker_on()
    flags.use("-devices.background_play")
    answer = _hidden_beat(party, speaker).json()
    assert answer["session"]["lease_expires_at"] == pytest.approx(clock.now + LEASE_SECONDS)
    assert "speaker_background" not in answer["session"]


def test_a_hidden_speaker_stays_online_in_the_devices_list(party, clock, monkeypatch):
    follow_clock(monkeypatch, clock)
    # the holdings route and the device check read database time themselves: the test clock too
    monkeypatch.setattr(local_media_api, "db_now", lambda _conn: clock.now)
    monkeypatch.setattr(playback_api, "db_now", lambda _conn: clock.now)
    speaker = party.speaker_on()
    _hidden_beat(party, speaker)
    clock.advance(50)  # past "seen in the last 30 seconds", inside the hidden lease
    listed = party.client.get("/api/local-media/holdings", headers=auth(ALICE)).json()
    [row] = [row for row in listed["devices"] if row["device_id"] == speaker]
    assert row["online"] is True
    clock.advance(BACKGROUND_LEASE_SECONDS)  # the lease ran out: it is not answering
    listed = party.client.get("/api/local-media/holdings", headers=auth(ALICE)).json()
    [row] = [row for row in listed["devices"] if row["device_id"] == speaker]
    assert row["online"] is False
