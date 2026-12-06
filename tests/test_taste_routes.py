"""The member's taste routes (src/selecta/taste/routes.py): the listening switch is honoured on the
server, the summary the browser reads, What Lucy remembers, workspace isolation, and one taste
read per planning request."""

# ruff: noqa: F811 -- imported pytest fixtures are intentionally requested by test arguments.

from __future__ import annotations

import time

import sqlalchemy as sa
from test_cloud_brain_mixes import _workspace
from test_cloud_brain_routes import ALICE, BOB, _auth, cloud  # noqa: F401

from selecta import flags
from selecta.cloud_brain import planning_routes
from selecta.engine_store import EngineStore
from selecta.persistence import new_id, transaction
from selecta.taste import graph
from selecta.taste.graph import load_taste
from selecta.taste.schema import workspace_listening_events


def _events(client, token, *events):
    return client.post(
        "/api/taste/listening-events", headers=_auth(token), json={"events": list(events)}
    )


def test_the_switch_off_keeps_nothing_and_the_snapshot_reads_nothing(cloud):
    client, engine, ids = cloud["client"], cloud["engine"], cloud["ids"]
    workspace = _workspace(cloud)
    skip = {"song_id": ids[1], "event": "skip", "heard_seconds": 5.0}
    assert _events(client, ALICE, skip, skip, skip).json() == {"recorded": 3, "learning": True}
    assert (
        ids[1]
        in client.get("/api/taste/summary", headers=_auth(ALICE)).json()["often_skipped_song_ids"]
    )

    assert client.get("/api/taste/settings", headers=_auth(ALICE)).json() == {
        "learn_from_listening": True
    }
    off = client.put(
        "/api/taste/settings", headers=_auth(ALICE), json={"learn_from_listening": False}
    )
    assert off.status_code == 200 and off.json() == {"learn_from_listening": False}

    # the route drops what arrives, and says so, so the browser stops sending
    assert _events(client, ALICE, skip).json() == {"recorded": 0, "learning": False}
    with transaction(engine, workspace) as conn:
        kept = conn.execute(
            sa.select(sa.func.count())
            .select_from(workspace_listening_events)
            .where(workspace_listening_events.c.workspace_id == workspace)
        ).scalar_one()
    assert kept == 3
    # and the snapshot ignores what was kept before
    taste = load_taste(engine, workspace)
    assert taste.learn_from_listening is False
    assert taste.often_skipped == frozenset() and taste.song_prior(ids[1]) == 0.0
    summary = client.get("/api/taste/summary", headers=_auth(ALICE)).json()
    assert summary["often_skipped_song_ids"] == [] and summary["learn_from_listening"] is False

    # on again: the earlier events count again; Bob's switch is his own
    client.put("/api/taste/settings", headers=_auth(ALICE), json={"learn_from_listening": True})
    assert load_taste(engine, workspace).often_skipped == frozenset({ids[1]})
    assert client.get("/api/taste/settings", headers=_auth(BOB)).json() == {
        "learn_from_listening": True
    }


def test_a_batch_drops_songs_that_are_not_this_workspaces(cloud):
    client, ids = cloud["client"], cloud["ids"]
    mine = {"song_id": ids[0], "event": "complete", "heard_seconds": 190.0}
    unknown = {"song_id": 987_654, "event": "skip", "heard_seconds": 3.0}
    assert _events(client, ALICE, mine, unknown).json() == {"recorded": 1, "learning": True}
    # Alice's songs are nobody else's: Bob's batch naming them keeps nothing
    assert _events(client, BOB, mine).json() == {"recorded": 0, "learning": True}
    too_many = client.post(
        "/api/taste/listening-events", headers=_auth(ALICE), json={"events": [mine] * 51}
    )
    assert too_many.status_code == 422
    one_by_one = client.post("/api/taste/listening-events", headers=_auth(ALICE), json=mine)
    assert one_by_one.status_code == 422


def test_old_events_are_let_go(cloud):
    client, engine, ids = cloud["client"], cloud["engine"], cloud["ids"]
    workspace = _workspace(cloud)
    with transaction(engine, workspace) as conn:
        conn.execute(
            sa.insert(workspace_listening_events).values(
                id=new_id(),
                workspace_id=workspace,
                song_id=ids[0],
                event="skip",
                heard_seconds=2.0,
                created_at=time.time() - (graph.LOOKBACK_DAYS + 1) * 86400.0,
            )
        )
    _events(client, ALICE, {"song_id": ids[1], "event": "complete", "heard_seconds": 180.0})
    with transaction(engine, workspace) as conn:
        left = (
            conn.execute(
                sa.select(workspace_listening_events.c.song_id).where(
                    workspace_listening_events.c.workspace_id == workspace
                )
            )
            .scalars()
            .all()
        )
    assert left == [ids[1]]


def test_the_summary_carries_every_favourite_and_the_priors(cloud):
    client, ids = cloud["client"], cloud["ids"]
    for song in ids[:3]:
        assert client.put(f"/api/taste/favourites/{song}", headers=_auth(ALICE)).status_code == 200
    summary = client.get("/api/taste/summary", headers=_auth(ALICE)).json()
    assert summary["favourite_song_ids"] == sorted(ids[:3])
    assert summary["song_priors"][str(ids[0])] == graph.FAVOURITE_LIFT
    assert summary["learn_from_listening"] is True
    # a song that is not Alice's cannot be her favourite, nor Bob's
    assert client.put("/api/taste/favourites/987654", headers=_auth(ALICE)).status_code == 404
    assert client.put(f"/api/taste/favourites/{ids[0]}", headers=_auth(BOB)).status_code == 404
    assert client.get("/api/taste/summary", headers=_auth(BOB)).json()["favourite_song_ids"] == []


def test_what_lucy_remembers_add_list_forget_and_isolation(cloud):
    client, engine = cloud["client"], cloud["engine"]
    workspace = _workspace(cloud)
    flags.use("+learning.lucy_memory")
    try:
        assert client.get("/api/taste/memory", headers=_auth(ALICE)).json()["rules"] == []
        made = client.post(
            "/api/taste/memory",
            headers=_auth(ALICE),
            json={"value": "  No explicit   songs before 9pm "},
        )
        assert made.status_code == 201, made.text
        rule = made.json()
        assert rule["words"] == "No explicit songs before 9pm" and rule["kind"] == "explicit"
        listed = client.get("/api/taste/memory", headers=_auth(ALICE)).json()["rules"]
        assert [one["id"] for one in listed] == [rule["id"]]
        assert load_taste(engine, workspace).house_rules == ("No explicit songs before 9pm",)

        # Bob sees none of it, and cannot forget it: his answer is the same as for a made-up id
        assert client.get("/api/taste/memory", headers=_auth(BOB)).json()["rules"] == []
        theirs = client.delete(f"/api/taste/memory/{rule['id']}", headers=_auth(BOB))
        missing = client.delete(f"/api/taste/memory/{new_id()}", headers=_auth(BOB))
        assert theirs.status_code == missing.status_code == 404
        assert theirs.json() == missing.json()

        assert (
            client.post(
                "/api/taste/memory", headers=_auth(ALICE), json={"value": "   "}
            ).status_code
            == 422
        )
        gone = client.delete(f"/api/taste/memory/{rule['id']}", headers=_auth(ALICE))
        assert gone.status_code == 200 and gone.json()["forgotten"] is True
        assert client.get("/api/taste/memory", headers=_auth(ALICE)).json()["rules"] == []
        assert load_taste(engine, workspace).house_rules == ()
    finally:
        flags.use(None)


def test_what_lucy_remembers_is_on_by_default_and_refused_when_off(cloud):
    client = cloud["client"]
    assert client.get("/api/taste/memory", headers=_auth(ALICE)).status_code == 200
    flags.use("-learning.lucy_memory")
    try:
        answer = client.get("/api/taste/memory", headers=_auth(ALICE))
        assert answer.status_code == 403 and answer.json()["code"] == "flag_off"
    finally:
        flags.use(None)


def test_plan_order_reads_the_taste_once(cloud, monkeypatch):
    client, ids = cloud["client"], cloud["ids"]
    store = EngineStore(cloud["engine"], _workspace(cloud))
    reads = []
    real = graph.load_taste

    def counted(engine, workspace_id, **kwargs):
        reads.append(workspace_id)
        return real(engine, workspace_id, **kwargs)

    monkeypatch.setattr(graph, "load_taste", counted)
    monkeypatch.setattr(planning_routes.planning, "MAX_ORDER_SONGS", 6)
    answer = client.post(
        "/api/planning/order",
        headers=_auth(ALICE),
        json={"songs": ids[:8], "idea": "pick", "count": 6},
    )
    assert answer.status_code == 200, answer.text
    assert reads == [store.workspace_id]
