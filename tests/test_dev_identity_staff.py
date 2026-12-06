"""The local identity provider answers the staff console's WorkOS staff organization calls
(admin.workos_staff, T-20261124-911c) in WorkOS's shape, so the Staff page works locally."""

from __future__ import annotations

import httpx
from fastapi.testclient import TestClient

from selecta.devstack import guard
from selecta.devstack.identity import IdentityConfig, create_identity_app
from selecta.devstack.settings import STAFF_ORGANIZATION_ID
from selecta.identity.workos import WorkOSClient


def test_memberships_factors_and_invitations_work_through_the_real_client(tmp_path, monkeypatch):
    monkeypatch.setenv("SELECTA_ENV", "development")
    monkeypatch.delenv("SELECTA_WORKOS_API_KEY", raising=False)
    app = create_identity_app(IdentityConfig(
        folder=tmp_path / "identity", base_url="http://127.0.0.1:8742", client_id="client_test",
        site_origins=("http://127.0.0.1:5199",), echo_mail=False))
    store = app.state.provider.store
    staff = store.create("dj@example.test", None, verified=True)
    other = store.create("guest@example.test", None, verified=True)
    store.mark_staff(staff.id)
    http = TestClient(app, base_url="http://127.0.0.1:8742", client=("127.0.0.1", 50000))

    def forward(request: httpx.Request) -> httpx.Response:
        answer = http.request(request.method, request.url.raw_path.decode(),
                              content=request.content, headers=dict(request.headers))
        return httpx.Response(answer.status_code, content=answer.content,
                              headers={"content-type": answer.headers.get("content-type", "")})

    client = WorkOSClient(guard.LOCAL_WORKOS_KEY, api_base="http://127.0.0.1:8742",
                          transport=httpx.MockTransport(forward))
    members = client.list_memberships(STAFF_ORGANIZATION_ID)
    assert [(m["user_id"], m["status"], m["email"]) for m in members] == [
        (staff.id, "active", "dj@example.test")]
    assert [f["type"] for f in client.list_auth_factors(staff.id)] == ["totp"]
    assert client.list_auth_factors(other.id) == []
    made = client.create_membership(STAFF_ORGANIZATION_ID, other.id)
    assert store.is_staff(other.id)
    client.set_membership_active(made["id"], False)
    assert not store.is_staff(other.id)
    sent = client.send_invitation(STAFF_ORGANIZATION_ID, "new@example.test", inviter_user_id=None)
    assert client.list_invitations(STAFF_ORGANIZATION_ID)[0]["state"] == "pending"
    assert client.revoke_invitation(sent["id"])["state"] == "revoked"
    assert client.list_memberships("org_someone_else") == []
