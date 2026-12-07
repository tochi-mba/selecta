"""Helpers that test_cloud_brain_routes.py shares with other test files.

They moved here so no test file imports another (T-20261207-43cf).
"""

from __future__ import annotations

import pytest
from brain_helpers import facts_body, sha_for, song_info
from cloud_helpers import cloud_settings
from cloud_world import CloudObjects, use_fake_storage
from fastapi.testclient import TestClient

from selecta.api_cloud import create_cloud_app
from selecta.identity.tokens import BadSignature, Claims
from selecta.persistence import make_engine, migrate, new_id

ALICE, BOB = "alice-token", "bob-token"


SEEDS = (1, 2, 3, 4, 5, 6, 7, 8)


TEMPOS = (120.0, 121.0, 119.0, 122.0, 120.5, 118.5, 121.5, 120.0)


class People:
    def __init__(self) -> None:
        self.claims = {
            token: Claims(
                subject=f"user_{token}",
                issued_at=1_000,
                expires_at=4_000_000_000,
                email=f"{token}@example.test",
                email_verified=True,
            )
            for token in (ALICE, BOB)
        }

    def verify(self, token: str) -> Claims:
        try:
            return self.claims[token]
        except KeyError:
            raise BadSignature("unknown test token") from None


def _auth(token: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {token}",
        "Origin": "https://app.test",
        "Idempotency-Key": new_id(),
    }


@pytest.fixture(name="cloud")
def fixture_cloud(tmp_path, monkeypatch):
    objects = CloudObjects()
    use_fake_storage(monkeypatch, objects)
    engine = make_engine(f"sqlite:///{tmp_path / 'cloud.sqlite'}")
    migrate.upgrade(engine)
    app = create_cloud_app(cloud_settings(), engine=engine, verifier=People())
    try:
        with TestClient(app) as client:
            for token in (ALICE, BOB):
                made = client.post(
                    "/api/onboarding/complete", headers=_auth(token), json={"age_confirmed": True}
                )
                assert made.status_code == 201, made.text
            songs = [
                {
                    "content_sha256": sha_for(seed),
                    "title": f"Song {seed}",
                    "artist": f"Artist {seed}",
                    "duration_s": 200.0,
                }
                for seed in (*SEEDS, 99)
            ]
            registered = client.post(
                "/api/local-media/songs", headers=_auth(ALICE), json={"songs": songs}
            )
            assert registered.status_code == 200, registered.text
            ids = [answer["song_id"] for answer in registered.json()["songs"]]
            for song_id, seed, bpm in zip(ids, SEEDS, TEMPOS, strict=False):
                saved = client.put(
                    f"/api/song-facts/{song_id}",
                    headers=_auth(ALICE),
                    json=facts_body(seed, sha=sha_for(seed), bpm=bpm),
                )
                assert saved.status_code == 200, saved.text
            yield {"client": client, "ids": ids[: len(SEEDS)], "unmeasured": ids[-1],
                   "engine": engine, "app": app}
    finally:
        engine.dispose()


def _infos(ids: list[int]) -> list:
    return [
        song_info(song_id, seed, title=f"Song {seed}", artist=f"Artist {seed}", bpm=bpm)
        for song_id, seed, bpm in zip(ids, SEEDS, TEMPOS, strict=False)
    ]
