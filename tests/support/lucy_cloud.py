"""Helpers that test_lucy_cloud.py shares with other test files.

They moved here so no test file imports another (T-20261207-43cf).
"""

from __future__ import annotations

import lucy_cloud_paths
import pytest
from cloud_party import auth

from selecta import flags
from selecta.lucy import cloud_agent
from selecta.lucy.providers import ScriptedProvider

BASE = "/api/lucy-cloud"


@pytest.fixture(name="lucy")
def fixture_lucy(party, monkeypatch, cloud_path):
    """Cloud Lucy on, a fake key in the environment, and a scripted model to drive turns. On
    the plain tools unless the test is run on both paths (`lucy_cloud_paths.cloud_path`)."""
    lucy_cloud_paths.use()
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key-not-real")
    scripted = {"provider": ScriptedProvider([])}
    party.app.state.lucy_cloud_provider = lambda settings, plan: scripted["provider"]
    party.extra["script"] = scripted
    yield party
    cloud_agent.RUNNER.wait()
    flags.use(None)


def script(party, steps: list[dict]) -> ScriptedProvider:
    provider = ScriptedProvider(steps)
    party.extra["script"]["provider"] = provider
    return provider


def songs(party, token: str, rows: list[tuple[str, str]]) -> list[int]:
    made = party.client.post(
        "/api/local-media/songs", headers=auth(token),
        json={"songs": [
            {"content_sha256": f"{abs(hash((token, t, a))) % 16**8:08x}" * 8, "title": t,
             "artist": a, "duration_s": 240.0}
            for t, a in rows
        ]},
    )
    assert made.status_code == 200, made.text
    return [entry["song_id"] for entry in made.json()["songs"]]


def converse(party, token: str) -> str:
    made = party.client.post(f"{BASE}/conversations", headers=auth(token), json={})
    assert made.status_code == 200, made.text
    return made.json()["id"]


def send(party, token: str, conversation: str, text: str, client_id: str = "c1"):
    answer = party.client.post(
        f"{BASE}/conversations/{conversation}/turns", headers=auth(token),
        json={"client_id": client_id, "text": text, "expected_revision": None},
    )
    cloud_agent.RUNNER.wait()
    return answer


def events(party, token: str, conversation: str) -> list[dict]:
    answer = party.client.get(f"{BASE}/conversations/{conversation}/events.json?after=0",
                              headers=auth(token))
    assert answer.status_code == 200, answer.text
    return answer.json()["events"]


def snapshot(party, token: str, conversation: str) -> dict:
    answer = party.client.get(f"{BASE}/conversations/{conversation}", headers=auth(token))
    assert answer.status_code == 200, answer.text
    return answer.json()
