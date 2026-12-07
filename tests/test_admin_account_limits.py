"""One account's own limits (admin.account_limits, T-20261124-22ca) and storage limits set through
billing.offers on every staff path (T-20261130-4eb7).

- an allowance with the account's own number counts against it, in the meter and when taken;
- clearing it puts the plan's number back; a stale view is refused; the change is audited;
- a storage limit applies at once, and a staff override of the plan keeps it (the override path
  sets storage through `offers.apply_storage_limit`, not the plan's bare number);
- with the flag off the plan's numbers apply.
"""

from __future__ import annotations

import time

import pytest
from cloud_admin_kit import audit_actions, make_world

from selecta.admin import account_limits
from selecta.persistence import transaction
from selecta.usage import allowances, quota

GB = 1_000_000_000


@pytest.fixture
def world(cloud_engine):
    built = make_world(cloud_engine, staff=("owner",))
    yield built
    built.http.__exit__(None, None, None)


def limits(world) -> dict:
    answer = world.get(f"/api/admin/customers/{world.users['customer']}/limits")
    assert answer.status_code == 200, answer.text
    return answer.json()


def set_limit(world, kind: str, value, version: str):
    return world.http.put(f"/api/admin/customers/{world.users['customer']}/limits/{kind}",
                          headers=world.headers("owner"),
                          json={"value": value, "reason": "pilot", "version": version})


def one(answer: dict, kind: str) -> dict:
    return next(item for item in answer["limits"] if item["kind"] == kind)


def test_an_accounts_own_allowance_is_what_counts_and_clearing_it_brings_the_plan_back(world):
    workspace = world.workspaces["customer"]
    before = one(limits(world), "analysis_song")
    assert before["own"] is None and before["applies"] == before["plan"]
    answer = set_limit(world, "analysis_song", 2, before["version"])
    assert answer.status_code == 200, answer.text
    assert one(answer.json(), "analysis_song")["applies"] == 2
    with transaction(world.engine) as conn:
        plan_limit = float(before["plan"])
        assert allowances.remaining(conn, workspace, "analysis_song", plan_limit).limit == 2
        assert allowances.try_consume(conn, workspace, "analysis_song", 2, plan_limit).ok
        assert not allowances.try_consume(conn, workspace, "analysis_song", 1, plan_limit).ok
    stale = set_limit(world, "analysis_song", 5, before["version"])
    assert stale.status_code == 409, stale.text
    now = one(limits(world), "analysis_song")
    cleared = set_limit(world, "analysis_song", None, now["version"])
    assert cleared.status_code == 200, cleared.text
    after = limits(world)
    assert one(after, "analysis_song")["own"] is None
    assert [row["ended_at"] is not None for row in after["history"]] == [True]
    assert sum("account.limit" in row["action"] for row in audit_actions(world.engine)) == 2


def test_a_storage_limit_applies_at_once_and_survives_a_plan_override(world):
    workspace = world.workspaces["customer"]
    before = one(limits(world), "storage_bytes")
    assert set_limit(world, "storage_bytes", 42 * GB, before["version"]).status_code == 200
    with transaction(world.engine) as conn:
        assert quota.usage(conn, workspace).limit_bytes == 42 * GB
    granted = world.post("/api/admin/overrides", "owner", workspace_id=workspace,
                         plan_id="premium", expires_at=time.time() + 86_400, reason="recovery")
    assert granted.status_code < 300, granted.text
    with transaction(world.engine) as conn:
        assert quota.usage(conn, workspace).limit_bytes == 42 * GB


def test_with_the_flag_off_the_plans_numbers_apply(world, monkeypatch):
    workspace = world.workspaces["customer"]
    before = one(limits(world), "export")
    assert set_limit(world, "export", 1, before["version"]).status_code == 200
    monkeypatch.setattr(account_limits, "enabled", lambda: False)
    with transaction(world.engine) as conn:
        assert account_limits.effective_limit(conn, workspace, "export", 30.0) == 30.0
    assert one(limits(world), "export")["applies"] == before["plan"]


def test_a_limit_outside_its_range_or_kind_is_refused(world):
    before = one(limits(world), "export")
    assert set_limit(world, "export", 10_000_000, before["version"]).status_code == 400
    assert set_limit(world, "lucy_turn.everyday", 5, before["version"]).status_code == 400
