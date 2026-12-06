"""HTTP coverage for the Rooms host, guest, moderation and display routes (ADR-0416)."""

# ruff: noqa: F811 -- imported pytest fixtures are intentionally requested by test arguments.

from __future__ import annotations

from cloud_party import ALICE, BOB, ORIGIN, auth, party  # noqa: F401


def join(party, code: str):
    client = party.guest_client()
    answer = client.post("/api/guest/join", json={"code": code})
    assert answer.status_code == 201, answer.text
    return client, answer.json()


def test_host_lifecycle_settings_and_workspace_isolation(party):
    assert party.client.get("/api/rooms/current", headers=auth(ALICE)).json() == {"room": None}

    opened = party.open_room(ALICE, request_mode="approve")
    room_id = opened["room"]["id"]
    original_code = opened["code"]
    assert opened["join_path"] == "/r/" + original_code.replace("-", "")
    assert opened["room"]["settings"]["request_mode"] == "approve"

    hidden = party.client.get(f"/api/rooms/{room_id}", headers=auth(BOB))
    missing = party.client.get(f"/api/rooms/{'0' * 32}", headers=auth(BOB))
    assert (hidden.status_code, hidden.json()) == (missing.status_code, missing.json())

    changed = party.client.patch(
        f"/api/rooms/{room_id}/settings",
        headers=auth(ALICE),
        json={"names_shown": True, "pending_per_guest": 2},
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["room"]["settings"]["names_shown"] is True
    assert changed.json()["room"]["settings"]["pending_per_guest"] == 2

    locked = party.client.post(f"/api/rooms/{room_id}/lock", headers=auth(ALICE))
    assert locked.status_code == 200 and locked.json()["room"]["status"] == "locked"
    unlocked = party.client.post(f"/api/rooms/{room_id}/unlock", headers=auth(ALICE))
    assert unlocked.status_code == 200 and unlocked.json()["room"]["status"] == "open"

    rotated = party.client.post(
        f"/api/rooms/{room_id}/code",
        headers=auth(ALICE),
        json={"remove_everyone": False},
    )
    assert rotated.status_code == 200, rotated.text
    assert rotated.json()["code"] != original_code

    ended = party.client.post(f"/api/rooms/{room_id}/end", headers=auth(ALICE))
    assert ended.status_code == 200 and ended.json()["room"]["status"] == "ended"
    assert ended.json()["code"] is None and ended.json()["join_path"] is None
    assert party.client.get("/api/rooms/current", headers=auth(ALICE)).json() == {"room": None}


def test_guest_search_request_vote_withdraw_nickname_and_leave(party):
    opened = party.open_room(ALICE, pending_per_guest=2, names_shown=True)
    room_id, code = opened["room"]["id"], opened["code"]
    first, first_join = join(party, code)
    second, _ = join(party, code)

    view = first.get(f"/api/guest/rooms/{room_id}")
    assert view.status_code == 200 and view.json()["guest_status"] == "active"
    assert view.json()["room_name"] == "Garden party"

    found = first.get(f"/api/guest/rooms/{room_id}/search", params={"q": "song 5"})
    assert found.status_code == 200 and found.json()["songs"][0]["song_id"] == 5

    asked = first.post(f"/api/guest/rooms/{room_id}/requests", json={"song_id": 5})
    assert asked.status_code == 201, asked.text
    request_id = asked.json()["request_id"]
    assert asked.json()["status"] == "accepted"

    voted = second.post(f"/api/guest/rooms/{room_id}/requests/{request_id}/vote")
    assert voted.status_code == 200, voted.text
    item = next(item for item in voted.json()["coming_up"] if item["request_id"] == request_id)
    assert item["votes"] == 2 and item["voted"] is True
    unvoted = second.delete(f"/api/guest/rooms/{room_id}/requests/{request_id}/vote")
    item = next(item for item in unvoted.json()["coming_up"] if item["request_id"] == request_id)
    assert item["votes"] == 1 and item["voted"] is False

    choices = first.get(f"/api/guest/rooms/{room_id}/nicknames")
    nickname = choices.json()["nicknames"][0]
    renamed = first.put(f"/api/guest/rooms/{room_id}/nickname", json={"nickname": nickname})
    assert renamed.status_code == 200 and renamed.json()["nickname"] == nickname

    withdrawn = first.delete(f"/api/guest/rooms/{room_id}/requests/{request_id}")
    assert withdrawn.status_code == 200
    mine = next(
        item for item in withdrawn.json()["my_requests"] if item["request_id"] == request_id
    )
    assert mine["status"] == "withdrawn"

    left = first.post(f"/api/guest/rooms/{room_id}/leave")
    assert left.status_code == 200 and left.json() == {"left": True}
    refused = first.get(f"/api/guest/rooms/{room_id}")
    assert refused.status_code == 401 and refused.json()["detail"]["code"] == "not_a_guest"
    assert first_join["nickname"]


def test_host_moderates_pending_guests_and_requests(party):
    opened = party.open_room(ALICE, join_mode="approve", request_mode="approve")
    room_id, code = opened["room"]["id"], opened["code"]
    guest, joined = join(party, code)
    guest_id = opened_guest_id = party.client.get(
        f"/api/rooms/{room_id}", headers=auth(ALICE)
    ).json()["guests"][0]["id"]
    assert joined["guest_status"] == "pending"

    pending = guest.get(f"/api/guest/rooms/{room_id}")
    assert pending.status_code == 200 and pending.json()["guest_status"] == "pending"
    refused = guest.post(f"/api/guest/rooms/{room_id}/requests", json={"song_id": 8})
    assert refused.status_code == 403
    assert refused.json()["detail"]["code"] == "awaiting_approval"
    approved = party.client.post(
        f"/api/rooms/{room_id}/guests/{guest_id}/approve", headers=auth(ALICE)
    )
    assert approved.status_code == 200

    asked = guest.post(f"/api/guest/rooms/{room_id}/requests", json={"song_id": 8})
    assert asked.status_code == 201 and asked.json()["status"] == "sent"
    request_id = asked.json()["request_id"]
    decided = party.client.post(
        f"/api/rooms/{room_id}/requests/{request_id}/approve", headers=auth(ALICE)
    )
    assert decided.status_code == 200
    assert decided.json()["coming_up"][0]["status"] == "accepted"
    passed = party.client.post(
        f"/api/rooms/{room_id}/requests/{request_id}/pass", headers=auth(ALICE)
    )
    assert passed.status_code == 200 and passed.json()["coming_up"] == []

    banned = party.client.post(
        f"/api/rooms/{room_id}/guests/{opened_guest_id}/ban", headers=auth(ALICE)
    )
    assert banned.status_code == 200
    refused = guest.get(f"/api/guest/rooms/{room_id}")
    assert refused.status_code == 403 and refused.json()["detail"]["code"] == "banned"


def test_display_pairs_reads_and_is_ended_by_the_host(party):
    opened = party.open_room(ALICE)
    room_id = opened["room"]["id"]
    display = party.guest_client()

    started = display.post("/api/display/pairings")
    assert started.status_code == 201, started.text
    waiting = display.get("/api/display/view")
    assert waiting.status_code == 200 and waiting.json()["state"] == "waiting"

    paired = party.client.post(
        f"/api/rooms/{room_id}/displays",
        headers=auth(ALICE),
        json={"pairing_code": started.json()["pairing_code"]},
    )
    assert paired.status_code == 200, paired.text
    assert paired.json()["displays"] == 1
    shown = display.get("/api/display/view")
    assert shown.status_code == 200 and shown.json()["state"] == "paired"
    assert shown.json()["room_name"] == "Garden party"
    assert shown.json()["join_path"] == opened["join_path"]

    unpaired = party.client.delete(f"/api/rooms/{room_id}/displays", headers=auth(ALICE))
    assert unpaired.status_code == 200 and unpaired.json()["displays"] == 0
    # the room is still on: the screen hears it was disconnected and shows a new code next look
    ended = display.get("/api/display/view")
    assert ended.status_code == 200 and ended.json()["state"] == "unpaired"


def test_cookie_authenticated_writes_reject_a_cross_site_origin(party):
    opened = party.open_room(ALICE)
    room_id, code = opened["room"]["id"], opened["code"]
    guest, _ = join(party, code)
    answer = guest.post(
        f"/api/guest/rooms/{room_id}/requests",
        headers={"Origin": "https://attacker.example"},
        json={"song_id": 3},
    )
    assert answer.status_code == 403
    assert answer.json()["detail"]["code"] == "origin_not_allowed"
    assert ORIGIN != "https://attacker.example"


def test_guest_votes_follow_the_hosts_own_flag_decision_not_the_build(party):
    import sqlalchemy as sa

    from selecta import flags
    from selecta.billing.schema import entitlement_overrides
    from selecta.persistence import transaction

    # without the one free room (rooms.first_free): while it is unused, a workspace on a plan
    # with no Rooms keeps the Rooms flags (rooms/first_free.py), so dropping to Free would not
    # take votes away. Without rooms.keep_opening_features too: with it on, the running room
    # keeps what it opened with (the test below).
    flags.use("-rooms.first_free,-rooms.keep_opening_features")
    opened = party.open_room(ALICE)
    room_id, code = opened["room"]["id"], opened["code"]
    guest, _ = join(party, code)
    asked = guest.post(f"/api/guest/rooms/{room_id}/requests", json={"song_id": 5})
    request_id = asked.json()["request_id"]
    assert guest.get(f"/api/guest/rooms/{room_id}").json()["votes_on"] is True
    # The host drops to Free: votes are on in the build but no longer on for the host.
    with transaction(party.engine) as conn:
        conn.execute(sa.update(entitlement_overrides)
                     .where(entitlement_overrides.c.workspace_id == party.workspaces[ALICE])
                     .values(expires_at=1.0))
    assert guest.get(f"/api/guest/rooms/{room_id}").json()["votes_on"] is False
    refused = guest.post(f"/api/guest/rooms/{room_id}/requests/{request_id}/vote")
    assert refused.status_code == 403 and refused.json()["detail"]["code"] == "flag_off"


def test_a_running_room_keeps_its_opening_features_when_the_plan_drops(party):
    """T-20261130-b4c0 and T-20261129-fc5c: a room opened on a paid plan keeps its opening
    features until it ends, even if the plan drops to Free mid-room; the next room opens on
    the plan as it is then."""
    import sqlalchemy as sa

    from selecta import flags
    from selecta.billing.schema import entitlement_overrides
    from selecta.persistence import transaction

    flags.use("-rooms.first_free")
    opened = party.open_room(ALICE)
    room_id, code = opened["room"]["id"], opened["code"]
    guest, _ = join(party, code)
    asked = guest.post(f"/api/guest/rooms/{room_id}/requests", json={"song_id": 5})
    request_id = asked.json()["request_id"]
    with transaction(party.engine) as conn:
        conn.execute(sa.update(entitlement_overrides)
                     .where(entitlement_overrides.c.workspace_id == party.workspaces[ALICE])
                     .values(expires_at=1.0))
    # the room still votes: the host's flags keep what it opened with
    assert guest.get(f"/api/guest/rooms/{room_id}").json()["votes_on"] is True
    voted = guest.post(f"/api/guest/rooms/{room_id}/requests/{request_id}/vote")
    assert voted.status_code == 200, voted.text
    # what the room opened with is the server's, never shown to or taken from the host
    host = party.client.get(f"/api/rooms/{room_id}", headers=auth(ALICE))
    if host.status_code == 200:
        assert "opened_with" not in str(host.json())
    ended = party.client.post(f"/api/rooms/{room_id}/end", headers=auth(ALICE))
    assert ended.status_code == 200, ended.text
    # once it ends the plan decides again: a Free host opens nothing
    again = party.client.post("/api/rooms", headers=auth(ALICE), json={"name": "Again"})
    assert again.status_code != 201
