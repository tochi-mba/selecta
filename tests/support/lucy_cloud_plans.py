"""Helpers that test_lucy_cloud_plans.py shares with other test files.

They moved here so no test file imports another (T-20261207-43cf).
"""

from __future__ import annotations

from typing import Any

import sqlalchemy as sa
from cloud_party import auth

from selecta import flags
from selecta.ai.schema import ai_runs
from selecta.lucy import (
    cloud_agent,
    cloud_weft,
)
from selecta.lucy.cloud_schema import lucy_cloud_proposals
from selecta.lucy.providers import ScriptedProvider
from selecta.persistence import transaction

BASE = "/api/lucy-cloud"


LIBRARY = [("Ye", "Burna Boy"), ("Last Last", "Burna Boy"), ("Anybody", "Burna Boy"),
           ("Essence", "Wizkid"), ("Rain", "Someone")]


THREE_STEPS = {"steps": [
    {"id": "found", "op": "tracks.search", "input": {"text": "Burna Boy"}},
    {"id": "two", "op": "tracks.pick", "input": {"from": "$found", "ordinals": [1, 2]}},
    {"id": "made", "op": "proposals.new",
     "input": {"from": "$two", "name": "Afro night", "summary": "Two by Burna Boy."}},
]}


def _party(party, monkeypatch, flag_text: str):
    flags.use(flag_text)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key-not-real")
    monkeypatch.delenv(cloud_weft.DIALECT_ENV, raising=False)
    monkeypatch.delenv(cloud_weft.OPS_ENV, raising=False)
    scripted = {"provider": ScriptedProvider([])}
    party.app.state.lucy_cloud_provider = lambda settings, plan: scripted["provider"]
    party.extra["script"] = scripted
    return party


class Watched(ScriptedProvider):
    """A scripted model that also keeps the tools and system blocks it was given."""

    def __init__(self, steps: list[dict]) -> None:
        super().__init__(steps)
        self.tools: list[list[dict]] = []
        self.systems: list[list[str]] = []

    async def turn(self, system, messages, tools, on_text):
        self.tools.append(list(tools))
        self.systems.append(list(system))
        return await super().turn(system, messages, tools, on_text)


def script(party, steps: list[dict]) -> Watched:
    provider = Watched(steps)
    party.extra["script"]["provider"] = provider
    return provider


def plan(steps: dict | Any, **more: Any) -> dict:
    return {"calls": [{"name": "selecta", "input": steps}], **more}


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
    assert answer.status_code == 200, answer.text
    cloud_agent.RUNNER.wait()
    return answer


def events(party, token: str, conversation: str) -> list[dict]:
    answer = party.client.get(f"{BASE}/conversations/{conversation}/events.json?after=0",
                              headers=auth(token))
    assert answer.status_code == 200, answer.text
    return answer.json()["events"]


def of(found: list[dict], kind: str) -> list[dict]:
    return [event for event in found if event["type"] == kind]


def revisions(party, token: str) -> list[Any]:
    with transaction(party.engine, party.workspaces[token]) as conn:
        return conn.execute(
            sa.select(lucy_cloud_proposals)
            .where(lucy_cloud_proposals.c.workspace_id == party.workspaces[token])
            .order_by(lucy_cloud_proposals.c.number)
        ).all()


def runs(party) -> list[Any]:
    with transaction(party.engine) as conn:
        return conn.execute(sa.select(ai_runs).order_by(ai_runs.c.started_at)).mappings().all()
