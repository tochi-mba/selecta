"""`DELETE /api/assets/{id}` asks for the same permission as its bulk twin.

Everyone invited to a business is a `business_member` of its workspace, which is view-only
(`authz.roles`). The single delete used to check membership alone, so a venue viewer could
delete the organisation's music one song at a time.
"""

from __future__ import annotations

from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from selecta.authz.roles import WorkspaceAction, WorkspaceRole, workspace_allows
from selecta.identity.tokens import Claims
from selecta.persistence import new_id
from selecta.routes import cloud_assets


def _client(engine, role: WorkspaceRole) -> TestClient:
    principal = SimpleNamespace(
        workspace=SimpleNamespace(id=new_id(), kind="business"), workspace_role=role,
        can=lambda action: workspace_allows(role, action))
    app = FastAPI()
    cloud_assets.install_routes(
        app, engine=engine,
        current_claims=lambda: Claims(subject="u", issued_at=0.0, expires_at=9e12),
        principal_for=lambda _engine, _claims, _header: principal)
    return TestClient(app)


def test_a_view_only_member_is_refused_on_both_delete_routes(sqlite_engine):
    assert not workspace_allows(WorkspaceRole.BUSINESS_MEMBER, WorkspaceAction.LIBRARY_WRITE)
    viewer = _client(sqlite_engine, WorkspaceRole.BUSINESS_MEMBER)
    for refused in (viewer.delete(f"/api/assets/{new_id()}"),
                    viewer.post("/api/assets/remove", json={"song_ids": [1]})):
        assert refused.status_code == 403, refused.text
        assert refused.json()["detail"]["code"] == "not_allowed"


def test_an_owner_gets_past_the_permission_to_the_lookup(sqlite_engine):
    owner = _client(sqlite_engine, WorkspaceRole.OWNER)
    missing = owner.delete(f"/api/assets/{new_id()}")
    assert missing.status_code == 404, missing.text
