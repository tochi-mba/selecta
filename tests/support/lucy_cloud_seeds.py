"""Helpers that test_lucy_cloud_seeds.py shares with other test files.

They moved here so no test file imports another (T-20261207-43cf).
"""

from __future__ import annotations

from cloud_party import auth

LIBRARY = [("Ye", "Burna Boy"), ("Essence", "Wizkid"), ("Rain", "Someone"), ("Calm", "Rema")]


def songs(party, token: str, rows=LIBRARY) -> list[int]:
    made = party.client.post(
        "/api/local-media/songs", headers=auth(token),
        json={"songs": [
            {"content_sha256": f"{abs(hash((token, t, a))) % 16**8:08x}" * 8, "title": t,
             "artist": a, "duration_s": 240.0}
            for t, a in rows]})
    assert made.status_code == 200, made.text
    return [entry["song_id"] for entry in made.json()["songs"]]


def conversation(party, token: str) -> str:
    made = party.client.post("/api/lucy-cloud/conversations", headers=auth(token), json={})
    assert made.status_code == 200, made.text
    return made.json()["id"]
