"""Helpers that test_cloud_rooms_browser_requests.py shares with other test files.

They moved here so no test file imports another (T-20261207-43cf).
"""

from __future__ import annotations

import pytest
from cloud_party import ALICE, auth, make_party

from selecta.rooms.cloud_ports import (
    BrowserPlanner,
)

WAITING = "/api/room-requests"


@pytest.fixture(name="party")
def fixture_party(cloud_engine):
    """The usual party, with the cloud app's own planner instead of the fake one."""
    built = make_party(cloud_engine, planner=BrowserPlanner(cloud_engine))
    yield built
    built.client.__exit__(None, None, None)


def join(party, code: str):
    client = party.guest_client()
    answer = client.post("/api/guest/join", json={"code": code})
    assert answer.status_code == 201, answer.text
    return client


def ask(guest, room_id: str, song_id: int) -> str:
    answer = guest.post(f"/api/guest/rooms/{room_id}/requests", json={"song_id": song_id})
    assert answer.status_code == 201, answer.text
    assert answer.json()["status"] == "accepted"
    return answer.json()["request_id"]


def waiting(party, token: str = ALICE) -> list[dict]:
    answer = party.client.get(WAITING, headers=auth(token))
    assert answer.status_code == 200, answer.text
    return answer.json()["requests"]


def my_request(guest, room_id: str, request_id: str) -> dict:
    view = guest.get(f"/api/guest/rooms/{room_id}").json()
    return next(item for item in view["my_requests"] if item["request_id"] == request_id)
