"""What Lucy remembers in Cloud: house rules read, kept and sent (ADR-0490 phase 5).

`memory.remember` keeps a rule only when the message asks, never twice; `memory.facts` reads
them; a turn's system block carries them, and `GET /api/lucy-cloud/memory` names them, only
while Settings shows What Lucy remembers (`learning.lucy_memory`). To-do T-20261130-cc14.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest
import sqlalchemy as sa
from cloud_party import CAROL, auth
from support.lucy_cloud_seeds import conversation

from selecta import flags
from selecta.lucy import cloud_ops, cloud_plans, cloud_port, cloud_seeds
from selecta.lucy.cloud_tools import CloudCtx
from selecta.persistence import transaction
from selecta.taste.schema import lucy_cloud_memory

pytest_plugins = ("cloud_party",)
ON = "+cloud.local_media +lucy.cloud_conversation +lucy.cloud_plans +learning.lucy_memory"
RULE = "No explicit songs before 9pm"


@pytest.fixture
def cloud(party):
    flags.use(ON)
    yield party
    flags.use(None)


def a_turn(party, text: str):
    ws = party.workspaces[CAROL]
    data = cloud_port.CloudData(CloudCtx(party.engine, ws, "u", conversation(party, CAROL), None))
    ctx = cloud_plans.RerunCtx(data)
    ctx.job = SimpleNamespace(text=text, page=None)
    return ctx


def run(ctx, steps):
    runtime = cloud_ops.bundle().runtime(limits={"maxParallel": 1})
    return asyncio.run(runtime.execute({"steps": steps}, {
        "ctx": ctx, "session": {"id": "s"}, "allowWrites": True}))


def test_a_rule_is_kept_once_when_asked_and_read_back(cloud):
    asked = a_turn(cloud, f"Remember this from now on: {RULE.lower()}")
    keep = [{"id": "k", "op": "memory.remember", "input": {"rule": RULE}}]
    first, again = run(asked, keep), run(asked, keep)
    assert first["ok"] and first["steps"][0]["data"] == {"remembered": RULE, "new": True}
    assert again["steps"][0]["data"]["new"] is False
    read = run(asked, [{"id": "f", "op": "memory.facts", "input": {}}])
    assert read["steps"][0]["data"] == [{"rule": RULE}]
    with transaction(cloud.engine, cloud.workspaces[CAROL]) as conn:
        assert conn.scalar(sa.select(sa.func.count()).select_from(lucy_cloud_memory)) == 1
    not_asked = run(a_turn(cloud, RULE), keep)
    assert not not_asked["ok"] and "remember" in not_asked["steps"][0]["error"]


def test_the_rules_reach_the_turn_and_the_memory_route_only_with_the_card_on(cloud):
    run(a_turn(cloud, "remember: no explicit songs before 9pm"),
        [{"id": "k", "op": "memory.remember", "input": {"rule": RULE}}])
    turn = SimpleNamespace(data=a_turn(cloud, "hi").data)
    assert RULE in cloud_seeds.house_rules(turn, decided=flags.on)
    assert cloud_seeds.house_rules(turn, decided=lambda _flag: False) == ""
    facts = cloud.client.get("/api/lucy-cloud/memory", headers=auth(CAROL)).json()["facts"]
    assert [fact["label"] for fact in facts] == [RULE] and facts[0]["kind"] == "explicit"
    flags.use(ON.replace("+learning.lucy_memory", "-learning.lucy_memory"))
    assert cloud.client.get("/api/lucy-cloud/memory", headers=auth(CAROL)).json()["facts"] == []
