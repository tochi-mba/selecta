"""Helpers that test_lucy_cloud_ops.py shares with other test files.

They moved here so no test file imports another (T-20261207-43cf).
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Any

import pytest
from cloud_party import auth

from selecta import flags
from selecta.lucy import cloud_ops, cloud_port
from selecta.lucy.cloud_tools import CloudCtx


@dataclass
class Turn:
    """What the core asks of a turn (`selecta.lucy.core.port.TurnCtx`)."""

    data: cloud_port.CloudData
    bundle: Any
    steps_run: int = 0
    finished_steps: set = field(default_factory=set)
    attempt: int = 1
    events: list = field(default_factory=list)
    runtime: Any = None
    session: str = "s"

    def emit(self, type: str, payload: dict, step: str | None = None) -> None:
        self.events.append((type, payload, step))


@pytest.fixture(name="cloud")
def fixture_cloud(party):
    flags.use("+cloud.local_media +lucy.cloud_conversation")
    yield party
    flags.use(None)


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


def a_mix(party, token: str, ids: list[int]) -> dict:
    made = party.client.post("/api/local-media/recipes", headers=auth(token),
                             json={"name": "Friday", "song_ids": ids})
    assert made.status_code == 200, made.text
    return made.json()["mix"]


def turn(party, token: str, *, measured: dict | None = None, session: str = "s",
         tags: bool = False) -> Turn:
    """A new turn: its own conversation, context, data port, runtime and store."""
    made = party.client.post("/api/lucy-cloud/conversations", headers=auth(token), json={})
    assert made.status_code == 200, made.text
    ctx = CloudCtx(party.engine, party.workspaces[token], "u", made.json()["id"], None)
    data = cloud_port.CloudData(ctx, measured={} if measured is None else measured, tags=tags)
    bundle = cloud_ops.bundle()
    runtime = bundle.runtime(limits={"maxParallel": 1})
    cloud_ops.seed(runtime.store, session, data)
    return Turn(data=data, bundle=bundle, runtime=runtime, session=session)


def run(one: Turn, steps: list[dict], *, proposals_on: bool = True) -> dict:
    include, _variant = cloud_ops.include_for(proposals_on=proposals_on)
    return asyncio.run(one.runtime.execute(
        {"steps": steps},
        {"ctx": one, "session": {"id": one.session}, "include": include,
         "allowWrites": proposals_on}))


def step(result: dict, name: str) -> dict:
    return next(s for s in result["steps"] if s["id"] == name)


LIBRARY = [("Ye", "Burna Boy"), ("Last Last", "Burna Boy"), ("Anybody", "Burna Boy"),
           ("Essence", "Wizkid"), ("Rain", "Someone")]
