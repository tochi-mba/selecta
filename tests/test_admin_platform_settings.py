"""Settings held in the database (admin.platform_settings, T-20261124-a859): a value set here
wins over its variable, every change is a row, roll back writes an older value again, a plan's
allowance is what an account on it counts against, and the public support address follows."""

from __future__ import annotations

import pytest
from cloud_admin_kit import audit_actions, make_world

from selecta.admin import platform_settings
from selecta.persistence import transaction
from selecta.usage import allowances


@pytest.fixture
def world(cloud_engine, monkeypatch):
    monkeypatch.delenv(platform_settings.SUPPORT_ENV, raising=False)
    platform_settings.forget()
    built = make_world(cloud_engine, staff=("owner",))
    yield built
    built.http.__exit__(None, None, None)
    platform_settings.forget()


def setting(world, key: str) -> dict:
    answer = world.get("/api/admin/settings")
    assert answer.status_code == 200, answer.text
    return next(item for item in answer.json()["settings"] if item["key"] == key)


def put(world, key: str, value, version: str):
    return world.http.put(f"/api/admin/settings/{key}", headers=world.headers("owner"),
                          json={"value": value, "reason": "launch", "version": version})


def test_the_support_address_set_here_wins_and_rolls_back(world, monkeypatch):
    assert world.http.get("/api/support-contact").json() == {
        "email": platform_settings.SUPPORT_DEFAULT}
    monkeypatch.setenv(platform_settings.SUPPORT_ENV, "help@example.test")
    first = setting(world, "support.email")
    assert first["applies"] == "help@example.test" and first["source"].startswith("the SELECTA")
    assert put(world, "support.email", "not an address", first["version"]).status_code == 400
    assert put(world, "support.email", "care@example.test", first["version"]).status_code == 200
    assert world.http.get("/api/support-contact").json() == {"email": "care@example.test"}
    second = setting(world, "support.email")
    assert second["source"] == "set here"
    assert put(world, "support.email", "late@example.test", first["version"]).status_code == 409
    assert put(world, "support.email", "desk@example.test", second["version"]).status_code == 200
    third = setting(world, "support.email")
    older = next(row for row in third["history"] if row["value"] == "care@example.test")
    back = world.http.post("/api/admin/settings/support.email/roll-back",
                           headers=world.headers("owner"),
                           json={"to": older["id"], "reason": "undo", "version": third["version"]})
    assert back.status_code == 200, back.text
    assert world.http.get("/api/support-contact").json() == {"email": "care@example.test"}
    assert len(setting(world, "support.email")["history"]) == 3
    assert sum("setting.support" in row["action"] for row in audit_actions(world.engine)) == 3


def test_a_plans_allowance_set_here_is_what_its_accounts_count_against(world):
    workspace = world.workspaces["customer"]
    key = "allowance.free.export"
    before = setting(world, key)
    assert put(world, key, 1, before["version"]).status_code == 200
    with transaction(world.engine) as conn:
        assert allowances.remaining(conn, workspace, "export", 99.0).limit == 1
        assert allowances.try_consume(conn, workspace, "export", 1, 99.0).ok
        assert not allowances.try_consume(conn, workspace, "export", 1, 99.0).ok
    after = setting(world, key)
    assert put(world, key, None, after["version"]).status_code == 200
    with transaction(world.engine) as conn:
        assert allowances.remaining(conn, workspace, "export", 99.0).limit == 99.0


def test_with_the_flag_off_the_variable_and_defaults_apply(world, monkeypatch):
    first = setting(world, "support.email")
    assert put(world, "support.email", "care@example.test", first["version"]).status_code == 200
    monkeypatch.setattr(platform_settings, "enabled", lambda: False)
    assert world.http.get("/api/support-contact").json() == {
        "email": platform_settings.SUPPORT_DEFAULT}
