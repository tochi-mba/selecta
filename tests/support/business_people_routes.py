"""Helpers that test_business_people_routes.py shares with other test files.

They moved here so no test file imports another (T-20261207-43cf).
"""

from __future__ import annotations

from dataclasses import dataclass
from uuid import uuid4

import pytest
import sqlalchemy as sa
from fastapi import FastAPI
from fastapi.testclient import TestClient

from selecta.business import orgs, venues, zones
from selecta.business.health import pin_hash
from selecta.business.people import routes as people_routes
from selecta.business.people.schema import (
    business_invitations,
    business_members,
    business_staff_pins,
    business_venue_roles,
)
from selecta.flags.rules import RulesCache
from selecta.identity.schema import session_revocations, users, workspace_members
from selecta.identity.tokens import Claims
from selecta.notify.mail import RecordingSender
from selecta.persistence import transaction
from selecta.playback.schema import devices

OWNER, SAM, ALEX, OTHER = "user-owner", "user-sam", "user-alex", "user-else"


EMAILS = {OWNER: "owner@example.test", SAM: "sam@example.test", ALEX: "alex@example.test",
          OTHER: "else@example.test"}


@dataclass
class _Workspace:
    id: str
    kind: str = "business"


@dataclass
class _User:
    id: str
    email: str
    email_verified: bool = True


@dataclass
class _Principal:
    workspace: _Workspace
    user: _User
    workspace_role: str = "owner"


@pytest.fixture(name="world")
def fixture_world(sqlite_engine, clock):
    with transaction(sqlite_engine) as conn:
        for user, email in EMAILS.items():
            conn.execute(users.insert().values(
                id=user, auth_subject=f"auth|{user}", email=email, email_verified=True,
                timezone="UTC", age_confirmed=True, created_at=0.0))
        crown = orgs.create(conn, owner_user_id=OWNER, name="The Crown Group", now=1)["id"]
        other = orgs.create(conn, owner_user_id=OTHER, name="Harbour Cafes", now=1)["id"]
        personal = orgs.create(conn, owner_user_id=SAM, name="Sam's music", now=1)["id"]
    with transaction(sqlite_engine, crown) as conn:
        camden = venues.create(conn, crown, name="Camden", timezone="Europe/London",
                               country="GB", now=1)["id"]
        soho = venues.create(conn, crown, name="Soho", timezone="Europe/London",
                             country="GB", now=1)["id"]
        bar = zones.create(conn, crown, camden, name="Bar", now=1)["id"]
    with transaction(sqlite_engine, other) as conn:
        quay = venues.create(conn, other, name="Quay", timezone="Europe/London",
                             country="GB", now=1)["id"]
    return {"crown": crown, "other": other, "personal": personal, "camden": camden,
            "soho": soho, "bar": bar, "quay": quay}


@pytest.fixture(name="flags_on")
def fixture_flags_on():
    return {"business.roles": True, "business.orgs": True}


@pytest.fixture(name="outbox")
def fixture_outbox():
    return RecordingSender()


@pytest.fixture(name="client_for")
def fixture_client_for(sqlite_engine, world, flags_on, outbox):
    def build(user_id: str = OWNER, workspace_id: str | None = None) -> TestClient:
        app = FastAPI()
        default = workspace_id or world["crown"]

        def principal_for(_engine, _claims, header):
            return _Principal(_Workspace(header or default), _User(user_id, EMAILS[user_id]))

        people_routes.install_routes(
            app, engine=sqlite_engine,
            current_claims=lambda: Claims(subject=user_id, issued_at=0.0, expires_at=9e12),
            principal_for=principal_for, rules=RulesCache(sqlite_engine),
            flag_on=lambda _conn, _found, flag: flags_on.get(flag, False),
            site_url="https://app.test", sender=outbox,
        )
        return TestClient(app, headers={"X-Workspace-ID": default})

    return build


def _join(engine, org: str, user: str, *, org_role=None, venue_roles=None) -> None:
    with transaction(engine, org) as conn:
        conn.execute(workspace_members.insert().values(
            workspace_id=org, user_id=user, role="business_member", created_at=1))
        conn.execute(business_members.insert().values(
            id=f"m-{user}", workspace_id=org, organisation_id=org, user_id=user,
            email=EMAILS[user], org_role=org_role, status="active", source="invite",
            display_name=user, joined_at=1))
        for venue, role in (venue_roles or {}).items():
            conn.execute(business_venue_roles.insert().values(
                id=str(uuid4()), workspace_id=org, organisation_id=org, user_id=user,
                venue_id=venue, role=role, created_at=1))


def _sso(engine, org: str, *, verified: bool) -> None:
    from selecta.business.people.schema import business_sso_connections

    with transaction(engine, org) as conn:
        conn.execute(business_sso_connections.insert().values(
            id="sso-1", workspace_id=org, organisation_id=org, kind="saml",
            domains=[{"domain": "example.test", "verified": verified}], require_sso=False,
            allow_domain_join=True, status="active", directory_id="directory_1",
            created_at=1, updated_at=1))


class _Directory:
    def __init__(self, users):
        self.users = users

    def get_directory_user(self, directory_user_id):
        from selecta.identity.workos import WorkOSNotFound

        if directory_user_id not in self.users:
            raise WorkOSNotFound("gone")
        return self.users[directory_user_id]


# ---- checks the named ADR-0454 tests share with test_business_people_routes.py

def check_removing_someone_signs_them_out_and_keeps_kiosks(client_for, world, sqlite_engine,
                                                          clock):
    crown = world["crown"]
    _join(sqlite_engine, crown, SAM, venue_roles={world["camden"]: "staff"})
    with transaction(sqlite_engine, crown) as conn:
        for device_id, user, principal in (("phone", SAM, "person"), ("kiosk", None, "kiosk")):
            conn.execute(devices.insert().values(
                id=device_id, workspace_id=crown, user_id=user, principal=principal,
                name=device_id, kind="phone" if user else "desktop", capabilities={},
                created_at=1, last_seen_at=1))
        conn.execute(business_staff_pins.insert().values(
            id="pin-sam", workspace_id=crown, organisation_id=crown, venue_id=world["camden"],
            user_id=SAM, pin_hash=pin_hash("1234", "salt"), salt="salt", failures=0,
            created_at=1))

    removed = client_for().delete(f"/api/business/people/{SAM}")
    assert removed.status_code == 200, removed.text
    assert removed.json()["devices_signed_out"] == 1

    with transaction(sqlite_engine, crown) as conn:
        member = conn.execute(sa.select(business_members).where(
            business_members.c.user_id == SAM)).mappings().one()
        assert member["status"] == "removed"
        assert conn.execute(sa.select(business_venue_roles).where(
            business_venue_roles.c.user_id == SAM)).first() is None
        assert conn.execute(sa.select(business_staff_pins)).first() is None
        assert conn.execute(sa.select(workspace_members).where(
            workspace_members.c.workspace_id == crown,
            workspace_members.c.user_id == SAM)).first() is None
        signed_out = dict(conn.execute(sa.select(devices.c.id, devices.c.signed_out_at)).all())
        assert signed_out["phone"] is not None and signed_out["kiosk"] is None
    with transaction(sqlite_engine) as conn:
        # ADR-0452: removal never touches the personal workspace, so no account-wide cut-off.
        assert conn.execute(sa.select(session_revocations).where(
            session_revocations.c.user_id == SAM)).first() is None
    assert client_for(SAM).get("/api/business/orgs/" + crown + "/overview").status_code == 404


def check_the_last_owner_cannot_be_removed(client_for, world, sqlite_engine):
    _join(sqlite_engine, world["crown"], ALEX, org_role="admin")
    refused = client_for(ALEX).delete(f"/api/business/people/{OWNER}")
    assert refused.status_code in (403, 409)
    with transaction(sqlite_engine, world["crown"]) as conn:
        assert conn.execute(sa.select(business_invitations)).first() is None
        assert orgs.is_member(conn, world["crown"], OWNER)


def check_pin_names_the_person_and_locks_after_five_wrong_tries(client_for, world,
                                                               sqlite_engine):
    crown, camden = world["crown"], world["camden"]
    _join(sqlite_engine, crown, SAM, venue_roles={camden: "staff"})
    with transaction(sqlite_engine, crown) as conn:
        conn.execute(business_staff_pins.insert().values(
            id="pin-sam", workspace_id=crown, organisation_id=crown, venue_id=camden,
            user_id=SAM, pin_hash=pin_hash("2468", "pepper"), salt="pepper", failures=0,
            created_at=1))
    tablet = client_for(SAM)
    right = tablet.post(f"/api/business/venues/{camden}/pin", json={"pin": "2468"})
    assert right.json() == {"ok": True, "member_name": SAM, "role": "staff"}
    for _ in range(5):
        assert tablet.post(f"/api/business/venues/{camden}/pin",
                           json={"pin": "0000"}).json() == {"ok": False}
    locked = tablet.post(f"/api/business/venues/{camden}/pin", json={"pin": "2468"})
    assert locked.status_code == 429
    assert tablet.post(f"/api/business/venues/{world['quay']}/pin",
                       json={"pin": "2468"}).status_code == 404


def check_directory_sync_deactivation_offboards_the_member(world, sqlite_engine):
    from selecta.business.people import directory_sync

    crown = world["crown"]
    _sso(sqlite_engine, crown, verified=True)
    _join(sqlite_engine, crown, SAM, venue_roles={world["camden"]: "staff"})
    active = _Directory({"dir_user_sam": {"id": "dir_user_sam", "directory_id": "directory_1",
                                           "state": "active",
                                           "emails": [{"value": EMAILS[SAM]}]}})
    assert directory_sync.handle(sqlite_engine, active, "dsync.user.updated",
                                 {"id": "dir_user_sam", "directory_id": "directory_1"}) \
        == "processed"
    with transaction(sqlite_engine, crown) as conn:
        assert orgs.is_member(conn, crown, SAM)

    inactive = _Directory({"dir_user_sam": {**active.users["dir_user_sam"], "state": "inactive"}})
    directory_sync.handle(sqlite_engine, inactive, "dsync.user.updated",
                          {"id": "dir_user_sam", "directory_id": "directory_1"})
    with transaction(sqlite_engine, crown) as conn:
        assert not orgs.is_member(conn, crown, SAM)
        status = conn.execute(sa.select(business_members.c.status).where(
            business_members.c.user_id == SAM)).scalar()
        assert status == "removed"
