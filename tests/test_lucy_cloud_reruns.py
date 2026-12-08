"""A step card's filter edit, run again with no model (ADR-0490 phase 5, flag `lucy.reruns`).

`POST /api/lucy-cloud/plans/{plan}/rerun` runs a kept plan's read steps again with one search or
filter changed: through WeftAI's own rerun, writes refused, nothing proposed or saved, and only
in one of the person's own conversations. `TurnPlans` is the turn's plan store that keeps each
plan, with the ids (never the titles) of the songs its seeded names held.
"""

from __future__ import annotations

import asyncio
import time

import pytest
import sqlalchemy as sa
from cloud_party import BOB, CAROL, auth
from support.lucy_cloud_seeds import conversation, songs

from selecta import flags
from selecta.lucy import cloud_ops, cloud_plans, cloud_port
from selecta.lucy.cloud_plan_schema import lucy_cloud_plans
from selecta.lucy.cloud_schema import lucy_cloud_proposals
from selecta.lucy.cloud_tools import CloudCtx
from selecta.persistence import new_id, transaction

pytest_plugins = ("cloud_party",)
STEPS = [
    {"id": "s1", "op": "tracks.search", "input": {"text": "Burna"}},
    {"id": "s2", "op": "tracks.filter", "input": {"from": "$s1", "filters": [
        {"field": "artist", "op": "contains", "value": "Burna"}]}},
    {"id": "s3", "op": "proposals.new", "input": {"from": "$s2", "name": "Mine"}},
]


@pytest.fixture
def cloud(party):
    flags.use("+cloud.local_media +lucy.cloud_conversation +lucy.cloud_plans +lucy.reruns")
    yield party
    flags.use(None)


def keep(party, token: str, talk: str, steps=STEPS) -> str:
    plan_id, ws = new_id(), party.workspaces[token]
    with transaction(party.engine, ws) as conn:
        conn.execute(lucy_cloud_plans.insert().values(
            workspace_id=ws, id=plan_id, conversation_id=talk, turn_id=new_id(), steps=steps,
            outcome={step["id"]: "ok" for step in steps}, seeds={}, created_at=time.time()))
    return plan_id


def rerun(party, token: str, plan: str, step: str, filters: list[dict]):
    return party.client.post(f"/api/lucy-cloud/plans/{plan}/rerun", headers=auth(token),
                             json={"step": step, "filters": filters})


def test_a_search_runs_again_with_new_words_and_nothing_is_proposed(cloud):
    songs(cloud, CAROL)
    talk = conversation(cloud, CAROL)
    plan = keep(cloud, CAROL, talk)
    answer = rerun(cloud, CAROL, plan, "s1",
                   [{"field": "search", "op": "contains", "value": "Wizkid"}])
    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert body["ran"] == ["s1", "s2"] and set(body["cards"]) == {"s1", "s2"}
    assert body["cards"]["s1"]["count"] == 1 and body["cards"]["s2"]["count"] == 0
    assert [song["title"] for song in body["cards"]["s1"]["visual"]["items"]] == ["Essence"]
    # well under the 50 ms goal locally; generous here for a slow CI runner
    assert body["ms"] < 500, body["ms"]
    print(f"rerun took {body['ms']} ms")
    ws = cloud.workspaces[CAROL]
    with transaction(cloud.engine, ws) as conn:
        assert conn.scalar(sa.select(sa.func.count()).select_from(lucy_cloud_proposals)) == 0
        kept = conn.execute(sa.select(lucy_cloud_plans.c.steps).where(
            lucy_cloud_plans.c.id == plan)).scalar_one()
    assert kept[0]["input"] == {"text": "Wizkid"} and kept[2] == STEPS[2]


def test_a_filter_card_changes_its_rule_in_the_words_the_card_shows(cloud):
    songs(cloud, CAROL, rows=[("Ye", "Burna Boy"), ("Last Last", "Burna Boy"),
                             ("Calm", "Rema")])
    plan = keep(cloud, CAROL, conversation(cloud, CAROL), [
        {"id": "all", "op": "tracks.search", "input": {}},
        {"id": "pick", "op": "tracks.filter", "input": {"from": "$all", "filters": [
            {"field": "artist", "op": "contains", "value": "Burna"}]}}])
    answer = rerun(cloud, CAROL, plan, "pick",
                   [{"field": "artist", "op": "contains", "value": "Rema"}])
    assert answer.status_code == 200, answer.text
    # a rerun has no stored results to reuse, so the search runs again as it was written
    assert answer.json()["ran"] == ["all", "pick"]
    assert answer.json()["cards"]["all"]["count"] == 3
    assert answer.json()["cards"]["pick"]["count"] == 1
    assert cloud_plans.edited_input(
        {"op": "tracks.filter", "input": {"from": "$all"}},
        [{"field": "tempo", "op": "gte", "value": 120}])["filters"] == [
        {"field": "bpm", "op": "gte", "value": 120}]


def test_only_the_persons_own_plan_and_only_a_search_or_filter_reruns(cloud):
    songs(cloud, CAROL)
    plan = keep(cloud, CAROL, conversation(cloud, CAROL))
    search = [{"field": "search", "op": "contains", "value": "Rema"}]
    assert rerun(cloud, BOB, plan, "s1", search).status_code == 404
    assert rerun(cloud, CAROL, new_id(), "s1", search).status_code == 404
    assert rerun(cloud, CAROL, plan, "nope", search).status_code == 404
    refused = rerun(cloud, CAROL, plan, "s3", search)
    assert refused.status_code == 422 and refused.json()["detail"]["code"] == "not_editable"
    bad = rerun(cloud, CAROL, plan, "s2", [{"field": "colour", "op": "eq", "value": "red"}])
    assert bad.status_code == 200, bad.text  # an unknown field fails its step, with a card
    assert bad.json()["cards"]["s2"]["status"] == "failed" and not bad.json()["ok"]


def test_with_reruns_off_the_route_is_gone(cloud):
    plan = keep(cloud, CAROL, conversation(cloud, CAROL))
    flags.use("+cloud.local_media +lucy.cloud_conversation +lucy.cloud_plans -lucy.reruns")
    gone = rerun(cloud, CAROL, plan, "s1", [])
    assert gone.status_code == 403 and gone.json()["code"] == "flag_off"


def test_a_turns_plan_store_keeps_each_plan_with_song_ids_only(cloud):
    ids = songs(cloud, CAROL)
    talk = conversation(cloud, CAROL)
    ws = cloud.workspaces[CAROL]
    data = cloud_port.CloudData(CloudCtx(cloud.engine, ws, "u", talk, None))
    for keep_it in (True, False):
        plans = cloud_plans.TurnPlans(cloud.engine, ws, talk, new_id(), keep=keep_it)
        runtime = cloud_ops.bundle().runtime(limits={"maxParallel": 1}, plans=plans)
        plans.results = runtime.store
        picked = tuple(data.tracks_by_id(ids[:2]))
        runtime.store.set("s", {"id": "selected", "operation": "tracks.pick", "kind": "collection",
                                "type": "tracks", "data": picked, "items": picked, "count": 2,
                                "notices": (), "storedAt": time.time() * 1000})
        plans.next_plan = plan_id = new_id()
        result = asyncio.run(runtime.execute({"steps": [
            {"id": "two", "op": "tracks.filter", "input": {"from": "$selected", "filters": [
                {"field": "title", "op": "contains", "value": "e"}]}}]},
            {"ctx": cloud_plans.RerunCtx(data), "session": {"id": "s"}, "allowWrites": False}))
        assert result["ok"], result["text"]
        with transaction(cloud.engine, ws) as conn:
            row = conn.execute(sa.select(lucy_cloud_plans).where(
                lucy_cloud_plans.c.id == plan_id)).first()
        if not keep_it:
            assert row is None
            continue
        assert row.outcome == {"two": "ok"} and row.steps[0]["op"] == "tracks.filter"
        assert row.seeds == {"selected": {"type": "tracks", "ids": ids[:2]}}
        assert "Ye" not in str(row.seeds) and "Burna" not in str(row.seeds)
