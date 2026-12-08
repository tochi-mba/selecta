"""Helpers that test_bz_entitlement_routes.py shares with other test files.

They moved here so no test file imports another (T-20261207-43cf).
"""

from __future__ import annotations

import pytest

from selecta import flags
from selecta.business import entitlements as ent
from selecta.business import (
    orgs,
    venues,
    zones,
)
from selecta.business.hours_schema import venue_hours
from selecta.business.people.schema import business_members, business_venue_roles
from selecta.identity.schema import users, workspace_members
from selecta.persistence import transaction

OWNER, SAM = "user-owner", "user-sam"


ON = "+business.orgs,+business.schedules,+business.entitlements"


GB = ent.GB


@pytest.fixture(autouse=True, name="flags_on")
def fixture_flags_on():
    flags.use(ON)
    yield
    flags.use(None)


@pytest.fixture(name="world")
def fixture_world(sqlite_engine, clock):
    with transaction(sqlite_engine) as conn:
        for user in (OWNER, SAM):
            conn.execute(users.insert().values(
                id=user, auth_subject=f"auth|{user}", email=f"{user}@example.test",
                email_verified=True, timezone="UTC", age_confirmed=True, created_at=0.0))
        crown = orgs.create(conn, owner_user_id=OWNER, name="The Crown Group", now=1)["id"]
    with transaction(sqlite_engine, crown) as conn:
        camden = venues.create(conn, crown, name="Camden", timezone="Europe/London",
                               country="GB", now=1)["id"]
        soho = venues.create(conn, crown, name="Soho", timezone="Europe/London",
                             country="GB", now=1)["id"]
        bar = zones.create(conn, crown, camden, name="Bar", now=1)["id"]
        snug = zones.create(conn, crown, camden, name="Snug", now=1)["id"]
        conn.execute(workspace_members.insert().values(
            workspace_id=crown, user_id=SAM, role="business_member", created_at=1))
        conn.execute(business_members.insert().values(
            id="m-sam", workspace_id=crown, organisation_id=crown, user_id=SAM,
            email="sam@example.test", status="active", source="invite", joined_at=1))
        conn.execute(business_venue_roles.insert().values(
            id="r-sam", workspace_id=crown, organisation_id=crown, user_id=SAM,
            venue_id=camden, role="staff", created_at=1))
        for day in range(7):
            conn.execute(venue_hours.insert().values(
                id=f"h-{day}", workspace_id=crown, venue_id=camden, weekday=day,
                opens="10:00", closes="23:00", all_day=False))
    return {"crown": crown, "camden": camden, "soho": soho, "bar": bar, "snug": snug}
