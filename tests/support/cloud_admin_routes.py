"""Helpers that test_cloud_admin_routes.py shares with other test files.

They moved here so no test file imports another (T-20261207-43cf).
"""

from __future__ import annotations

import time
from dataclasses import dataclass

import pytest
from cloud_helpers import cloud_settings
from fastapi.testclient import TestClient

from selecta.admin.schema import staff_change_windows
from selecta.api_cloud import create_cloud_app
from selecta.authz.schema import role_assignments
from selecta.identity import accounts, privileged
from selecta.identity.tokens import BadSignature, Claims
from selecta.persistence import db_now, new_id, transaction
from selecta.work.store import JobStore


class Tokens:
    def __init__(self) -> None:
        self.claims: dict[str, Claims] = {}

    def add(self, token: str, subject: str, *, session_id: str) -> Claims:
        now = time.time()
        claims = Claims(
            subject,
            now,
            now + 600,
            email=f"{subject}@example.test",
            email_verified=True,
            session_id=session_id,
            organization_id="staff-org",
        )
        self.claims[token] = claims
        return claims

    def verify(self, token: str) -> Claims:
        try:
            return self.claims[token]
        except KeyError:
            raise BadSignature("unknown test token") from None


@dataclass
class AdminWorld:
    http: TestClient
    engine: object
    headers: dict[str, str]
    denied_headers: dict[str, str]
    workspace_id: str
    customer_workspace_id: str
    store: JobStore
    tokens: Tokens


def _staff(conn, claims: Claims, role: str) -> tuple[str, str]:
    principal = accounts.provision(conn, claims, age_confirmed=True)
    now = db_now(conn)
    conn.execute(
        role_assignments.insert().values(
            id=new_id(),
            user_id=principal.user.id,
            role=role,
            scope_type="platform",
            scope_id="*",
            issued_by=principal.user.id,
            reason="route test",
            created_at=now,
        )
    )
    session = privileged.start(conn, claims, staff_organization_id="staff-org", lifetime=3600)
    # These tests act, so the session has pressed "Make changes" (doc 07b §7B.7).
    conn.execute(staff_change_windows.insert().values(
        session_id=session.id, user_id=session.user_id, opened_at=now, until=session.expires_at))
    return principal.workspace.id, session.id


@pytest.fixture(name="admin_world")
def fixture_admin_world(cloud_engine):
    tokens = Tokens()
    owner_claims = tokens.add("owner", "staff-owner", session_id="owner-workos-session")
    auditor_claims = tokens.add("auditor", "staff-auditor", session_id="audit-workos-session")
    customer_claims = tokens.add("customer", "customer", session_id="customer-session")
    with transaction(cloud_engine) as conn:
        workspace_id, owner_session = _staff(conn, owner_claims, "owner")
        _, auditor_session = _staff(conn, auditor_claims, "auditor")
        customer = accounts.provision(conn, customer_claims, age_confirmed=True)
    app = create_cloud_app(cloud_settings(), engine=cloud_engine, verifier=tokens)
    store = JobStore(cloud_engine)
    with TestClient(app) as http:
        yield AdminWorld(
            http=http,
            engine=cloud_engine,
            headers={
                "Authorization": "Bearer owner",
                "X-Admin-Session": owner_session,
            },
            denied_headers={
                "Authorization": "Bearer auditor",
                "X-Admin-Session": auditor_session,
            },
            workspace_id=workspace_id,
            customer_workspace_id=customer.workspace.id,
            store=store,
            tokens=tokens,
        )


# One body that satisfies every admin request model, so validation never answers first.
EVERY_FIELD = {
    "reason": "permission sweep",
    "workspace_id": "w-none",
    "workspace_ids": ["w-1", "w-2"],
    "plan_id": "standard",
    "expires_at": time.time() + 3600,
    "user_id": "u-none",
    "role": "support",
    "version": 1,
    "on": True,
    "action": "kill_switch",
    "params": {},
    "asset_id": "a-none",
    "complainant": "A label",
    "work": "A song",
    "payload_hash": "0" * 64,
    "owner_user_id": "u-none",
    "org_name": "Permission sweep pilot",
    "venues": [{"name": "Test venue", "timezone": "Europe/London", "country": "GB"}],
    "amount_minor": 100,
    "charge_id": "ch_none",
    "term_start": 0,
    "term_end": 1,
    "venue_count": 1,
    "zone_count": 1,
    "seat_count": 1,
    "price_minor": 0,
    "currency": "GBP",
    "invoice_terms": "net 30",
    "multiplier_milli": 1000,  # the Lucy usage multiplier and cutover (ADR-0477 to ADR-0484)
    "when": "cancel",
    "name": "Permission sweep segment",  # segments, settings and the WorkOS staff organization
    "definition": {"all": []},
    "flag_id": "requests",
    "to": "row-none",
    "email": "sweep@example.test",
    # the redesigned console (doc 07b)
    "body": "A staff note",
    "text": "A status banner",
    "mode": "hosted",
    "value": "default",
    "why": "requested_by_customer",
    # the Workers page
    "type": "analyse.song",
    "hours": 24,
    "monthly_usd": 100,
}


def _staff_without_roles(admin_world) -> dict[str, str]:
    claims = admin_world.tokens.add("roleless", "staff-roleless", session_id="roleless-session")
    with transaction(admin_world.engine) as conn:
        accounts.provision(conn, claims, age_confirmed=True)
        session = privileged.start(conn, claims, staff_organization_id="staff-org", lifetime=3600)
    return {"Authorization": "Bearer roleless", "X-Admin-Session": session.id}
