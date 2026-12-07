"""Helpers that test_cloud_rooms_first_free.py shares with other test files.

They moved here so no test file imports another (T-20261207-43cf).
"""

from __future__ import annotations

from cloud_party import CAROL, auth


def open_room(party, token: str = CAROL, name: str = "First party"):
    return party.client.post("/api/rooms", headers=auth(token), json={"name": name})


def end_room(party, room_id: str, token: str = CAROL) -> None:
    answer = party.client.post(f"/api/rooms/{room_id}/end", headers=auth(token))
    assert answer.status_code == 200, answer.text
