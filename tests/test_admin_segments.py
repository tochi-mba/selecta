"""Saved segments and bulk configuration (admin.segments, T-20261124-c58a): a list keeps
workspace ids, a filter follows the accounts, a bulk switch needs the dry run's digest and the
count, waits as a delayed action, and writes one rules version with every account switched."""

from __future__ import annotations

import pytest
from cloud_admin_kit import audit_actions, make_due, make_world

from selecta.admin.account_config import account_value
from selecta.flags import rules as flag_rules

FLAG = "rooms"


@pytest.fixture
def world(cloud_engine):
    built = make_world(cloud_engine, staff=("owner",))
    yield built
    built.http.__exit__(None, None, None)


def save(world, name: str, definition: dict):
    return world.post("/api/admin/segments", "owner", name=name, definition=definition)


def test_a_list_keeps_workspace_ids_and_a_filter_follows_the_accounts(world):
    listed = save(world, "Pilot", {"kind": "list",
                                   "accounts": ["customer@example.test",
                                                world.workspaces["customer2"], "nobody@x.test"]})
    assert listed.status_code == 201, listed.text
    body = listed.json()
    assert body["definition"] == {"kind": "list", "unmatched": 1, "workspace_ids": sorted(
        [world.workspaces["customer"], world.workspaces["customer2"]])}
    assert "customer@example.test" not in str(body)
    free = save(world, "Everyone on Free", {"kind": "filter", "plan": "free"}).json()
    assert free["count"] >= 2
    assert save(world, "Empty", {"kind": "filter"}).status_code == 400
    names = [s["name"] for s in world.get("/api/admin/segments").json()["segments"]]
    assert names[:2] == ["Everyone on Free", "Pilot"]
    assert world.post(f"/api/admin/segments/{free['id']}/archive").status_code == 200
    assert "Everyone on Free" not in [
        s["name"] for s in world.get("/api/admin/segments").json()["segments"]]


def test_a_bulk_switch_runs_after_the_dry_run_and_the_wait(world):
    segment = save(world, "Pilot", {"kind": "list", "accounts": [
        world.workspaces["customer"], world.workspaces["customer2"]]}).json()
    path = f"/api/admin/segments/{segment['id']}/configure"
    dry = world.post(f"{path}/dry-run", flag_id=FLAG, value="off").json()
    assert dry["count"] == 2 and dry["changing"] == 2
    assert world.post(path, flag_id=FLAG, value="off", reason="pilot").status_code == 409
    wrong = world.post(path, flag_id=FLAG, value="off", reason="pilot", version=dry["digest"],
                       confirm="3")
    assert wrong.status_code == 400, wrong.text
    queued = world.post(path, flag_id=FLAG, value="off", reason="pilot", version=dry["digest"],
                        confirm="2")
    assert queued.status_code == 202, queued.text
    action_id = queued.json()["action"]["id"]
    with world.engine.connect() as conn:
        rules = flag_rules.current_rules(conn, FLAG)
    assert account_value(rules, world.workspaces["customer"]) == "default"
    make_due(world.engine, action_id)
    done = world.post(f"/api/admin/actions/{action_id}/execute")
    assert done.json()["ok"] is True, done.text
    with world.engine.connect() as conn:
        rules = flag_rules.current_rules(conn, FLAG)
    assert {account_value(rules, world.workspaces[name]) for name in ("customer", "customer2")} \
        == {"off"}
    assert audit_actions(world.engine, action="admin.segment.configured")
