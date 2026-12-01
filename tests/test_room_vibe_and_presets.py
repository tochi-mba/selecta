"""Room vibe from a guest's phone, presets over HTTP, and Learn from guests (rooms.vibe_pulse,
rooms.presets, rooms.learn_from_guests)."""

# ruff: noqa: F811 -- imported pytest fixtures are intentionally requested by test arguments.

from __future__ import annotations

import pytest
from cloud_party import ALICE, BOB, auth, party  # noqa: F401

from selecta import flags
from selecta.rooms.host_features import learns_from_guests, offered, on_screen
from selecta.rooms.presets import BUILTIN_PRESETS
from selecta.rooms.settings import RoomSettings
from selecta.rooms.vibe_pulse import VIBE_PULSES


def _join(party, code: str):
    client = party.guest_client()
    answer = client.post("/api/guest/join", json={"code": code})
    assert answer.status_code == 201, answer.text
    return client


@pytest.fixture(autouse=True)
def _fresh_window():
    yield
    VIBE_PULSES._votes.clear()


def test_a_guest_sets_the_vibe_and_the_host_and_pulse_see_counts_only(party):
    opened = party.open_room(ALICE)
    room_id = opened["room"]["id"]
    first, second = _join(party, opened["code"]), _join(party, opened["code"])
    for guest, direction in ((first, "higher"), (second, "higher"), (first, "chill")):
        sent = guest.post(f"/api/guest/rooms/{room_id}/vibe", json={"direction": direction})
        assert sent.status_code == 200, sent.text
    # the first guest changed their mind: one standing choice each
    assert sent.json()["vibe_pulse"] == {
        "higher": 1,
        "steady": 0,
        "chill": 1,
        "total": 2,
        "direction": "steady",
    }

    pulse = first.get(f"/api/guest/rooms/{room_id}/pulse").json()
    assert pulse["features"]["vibe"] is True and pulse["shows"]["vibe"] is True
    assert pulse["vibe_pulse"]["total"] == 2
    host = party.client.get(f"/api/rooms/{room_id}/pulse", headers=auth(ALICE)).json()
    assert host["vibe_pulse"]["total"] == 2
    assert "guest" not in repr(host["vibe_pulse"])

    # only kind directions
    refused = first.post(f"/api/guest/rooms/{room_id}/vibe", json={"direction": "lower"})
    assert refused.status_code == 422


def test_the_vibe_is_refused_with_reactions_off_or_the_flag_off_and_for_a_banned_guest(party):
    quiet = party.open_room(ALICE, reactions=False)
    guest = _join(party, quiet["code"])
    off = guest.post(f"/api/guest/rooms/{quiet['room']['id']}/vibe", json={"direction": "steady"})
    assert off.status_code in (403, 409) and off.json()["detail"]["code"] == "feature_off", off.text

    ended = party.client.post(f"/api/rooms/{quiet['room']['id']}/end", headers=auth(ALICE))
    assert ended.status_code == 200, ended.text
    opened = party.open_room(ALICE)
    room_id = opened["room"]["id"]
    guest = _join(party, opened["code"])
    flags.use("-rooms.vibe_pulse")
    try:
        dark = guest.post(f"/api/guest/rooms/{room_id}/vibe", json={"direction": "steady"})
        assert dark.status_code == 403
    finally:
        flags.use(None)

    assert (
        guest.post(f"/api/guest/rooms/{room_id}/vibe", json={"direction": "chill"}).status_code
        == 200
    )
    guest_id = party.client.get(f"/api/rooms/{room_id}", headers=auth(ALICE)).json()["guests"][0][
        "id"
    ]
    banned = party.client.post(f"/api/rooms/{room_id}/guests/{guest_id}/ban", headers=auth(ALICE))
    assert banned.status_code == 200
    # a banned guest's standing choice is forgotten with their taps, and they cannot add another
    assert VIBE_PULSES.summary(room_id)["total"] == 0
    again = guest.post(f"/api/guest/rooms/{room_id}/vibe", json={"direction": "chill"})
    assert again.status_code == 403 and again.json()["detail"]["code"] == "banned"


def test_presets_over_http_are_the_hosts_own(party):
    listed = party.client.get("/api/room-presets", headers=auth(ALICE))
    assert listed.status_code == 200
    assert [one["id"] for one in listed.json()["presets"]] == [one["id"] for one in BUILTIN_PRESETS]
    # the ready-made ones start with Learn from guests unticked, as a new room does
    assert all(one["settings"]["learn_from_guests"] is False for one in BUILTIN_PRESETS)

    saved = party.client.post(
        "/api/room-presets",
        headers=auth(ALICE),
        json={"name": "Friday", "settings": {"rounds": False, "learn_from_guests": True}},
    )
    assert saved.status_code == 201, saved.text
    assert saved.json()["settings"]["rounds"] is False
    assert (
        party.client.post(
            "/api/room-presets",
            headers=auth(ALICE),
            json={"name": "Bad", "settings": {"votes": "yes"}},
        ).status_code
        == 400
    )

    bobs = party.client.get("/api/room-presets", headers=auth(BOB)).json()["presets"]
    assert "Friday" not in [one["name"] for one in bobs]
    assert (
        party.client.delete(
            f"/api/room-presets/{saved.json()['id']}", headers=auth(BOB)
        ).status_code
        == 404
    )
    assert (
        party.client.delete(
            f"/api/room-presets/{saved.json()['id']}", headers=auth(ALICE)
        ).status_code
        == 200
    )


def test_learn_from_guests_starts_unticked_and_its_flag_off_means_rooms_learn():
    fresh = RoomSettings()
    assert fresh.learn_from_guests is False
    assert learns_from_guests(fresh) is False
    assert learns_from_guests(RoomSettings(learn_from_guests=True)) is True
    flags.use("-rooms.learn_from_guests")
    try:
        assert learns_from_guests(fresh) is True
    finally:
        flags.use(None)


def test_the_vibe_rides_on_reactions_and_shows_with_the_screens_reactions():
    decided = {"rooms.reactions": True, "rooms.vibe_pulse": True}
    on = offered(RoomSettings(), decided)
    assert on["vibe"] is True
    assert offered(RoomSettings(reactions=False), decided)["vibe"] is False
    assert offered(RoomSettings(), {**decided, "rooms.vibe_pulse": False})["vibe"] is False
    assert on_screen(RoomSettings(), on)["vibe"] is True
    assert on_screen(RoomSettings(screen_reactions=False), on)["vibe"] is False
