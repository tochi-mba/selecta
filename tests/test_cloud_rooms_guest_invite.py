"""The guest's one link, as the server decides it (flag `rooms.guest_invite`, T-20261126-ec51).

The guest page shows "Host your own night with SelectaDJ" only when the server says it may:
the feature is on for the host and the host has left it on in their room. The page itself
waits for one of the guest's requests to be accepted (web/src/guest/hostInvite.test.ts).
"""

from __future__ import annotations

from cloud_party import ALICE, auth

from selecta import flags

pytest_plugins = ("cloud_party",)


def join(party, code: str):
    guest = party.guest_client()
    answer = guest.post("/api/guest/join", json={"code": code})
    assert answer.status_code == 201, answer.text
    return guest, answer.json()["room_id"]


def test_the_guest_page_is_told_it_may_show_the_link(party):
    opened = party.open_room(ALICE)
    guest, room_id = join(party, opened["code"])

    assert opened["room"]["settings"]["host_invite"] is True
    assert guest.get(f"/api/guest/rooms/{room_id}").json()["host_invite"] is True


def test_the_host_can_take_the_link_off_their_room(party):
    opened = party.open_room(ALICE)
    guest, room_id = join(party, opened["code"])

    saved = party.client.patch(
        f"/api/rooms/{room_id}/settings", headers=auth(ALICE), json={"host_invite": False}
    )

    assert saved.status_code == 200, saved.text
    assert saved.json()["room"]["settings"]["host_invite"] is False
    assert "host_invite" not in guest.get(f"/api/guest/rooms/{room_id}").json()


def test_with_the_flag_off_neither_page_hears_of_it(party):
    flags.use("-rooms.guest_invite")
    opened = party.open_room(ALICE)
    guest, room_id = join(party, opened["code"])

    assert "host_invite" not in opened["room"]["settings"]
    assert "host_invite" not in guest.get(f"/api/guest/rooms/{room_id}").json()
