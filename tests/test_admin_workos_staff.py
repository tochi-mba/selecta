"""The WorkOS staff organization from the console (admin.workos_staff, T-20261124-911c).

A fake WorkOS behind `httpx.MockTransport`, shaped like WorkOS's API reference, answers every
call; nothing reaches the network. Giving a role adds the person to the staff organization,
revoking their last role deactivates the membership, Staff reads each member's MFA factors, and
invitations never carry their token or accept link.
"""

from __future__ import annotations

import json
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from cloud_admin_kit import audit_actions, make_world

from selecta.identity.workos import WorkOSClient

ORG = "staff-org"
SECRET = "JBSWY3DPEHPK3PXP"


class FakeWorkOS:
    """Memberships, invitations and factors in memory, answering as WorkOS does."""

    def __init__(self) -> None:
        self.memberships: dict[str, dict] = {}
        self.invitations: dict[str, dict] = {}
        self.factors: dict[str, list[dict]] = {}
        self.calls: list[tuple[str, str]] = []
        self.down = False

    def member(self, user_id: str, status: str = "active", email: str | None = None) -> str:
        membership_id = f"om_{len(self.memberships) + 1}"
        self.memberships[membership_id] = {
            "object": "organization_membership", "id": membership_id, "user_id": user_id,
            "organization_id": ORG, "status": status, "role": {"slug": "member"},
            "created_at": "2026-12-01T10:00:00.000Z",
            "user": {"object": "user", "id": user_id, "email": email or f"{user_id}@x.test"}}
        return membership_id

    @staticmethod
    def listed(data: list[dict], after: str | None = None) -> httpx.Response:
        return httpx.Response(200, json={"object": "list", "data": data,
                                         "list_metadata": {"before": None, "after": after}})

    def __call__(self, request: httpx.Request) -> httpx.Response:
        url = urlsplit(str(request.url))
        query = {k: v[-1] for k, v in parse_qs(url.query).items()}
        self.calls.append((request.method, url.path))
        if self.down:
            return httpx.Response(503, json={"message": "down"})
        path = url.path
        if path == "/user_management/organization_memberships" and request.method == "GET":
            assert query["organization_id"] == ORG
            rows = [m for m in self.memberships.values() if m["status"] == query["statuses"]]
            # two pages, to follow list_metadata.after
            if "after" not in query and len(rows) > 1:
                return self.listed(rows[:1], after="cursor-1")
            return self.listed(rows[1:] if "after" in query else rows)
        if path == "/user_management/organization_memberships" and request.method == "POST":
            body = json.loads(request.content)
            assert body["organization_id"] == ORG
            return httpx.Response(201, json=self.memberships[self.member(body["user_id"])])
        if path.startswith("/user_management/organization_memberships/"):
            membership_id, verb = path.rsplit("/", 2)[-2:]
            assert request.method == "PUT"
            self.memberships[membership_id]["status"] = (
                "active" if verb == "reactivate" else "inactive")
            return httpx.Response(200, json=self.memberships[membership_id])
        if path.endswith("/auth_factors"):
            user_id = path.split("/")[-2]
            return self.listed(self.factors.get(user_id, []))
        if path == "/user_management/invitations" and request.method == "GET":
            return self.listed(list(self.invitations.values()))
        if path == "/user_management/invitations" and request.method == "POST":
            body = json.loads(request.content)
            invitation_id = f"invitation_{len(self.invitations) + 1}"
            self.invitations[invitation_id] = {
                "object": "invitation", "id": invitation_id, "email": body["email"],
                "state": "pending", "organization_id": body["organization_id"],
                "inviter_user_id": body.get("inviter_user_id"), "role_slug": "member",
                "token": "Z1uX3RbwcIl5fIGJJJCXXisdI",
                "accept_invitation_url": "https://auth.example.test/invite?token=Z1uX3Rbw",
                "expires_at": "2026-12-13T10:00:00.000Z", "created_at": "2026-12-06T10:00:00.000Z"}
            return httpx.Response(201, json=self.invitations[invitation_id])
        if path.startswith("/user_management/invitations/"):
            invitation_id, verb = path.rsplit("/", 2)[-2:]
            if verb == "revoke":
                self.invitations[invitation_id]["state"] = "revoked"
            return httpx.Response(200, json=self.invitations[invitation_id])
        return httpx.Response(404, json={"message": "not found"})


@pytest.fixture
def world(cloud_engine):
    built = make_world(cloud_engine, staff=("owner", "auditor"))
    fake = FakeWorkOS()
    fake.member("subject-owner", email="owner@example.test")
    fake.factors["subject-owner"] = [{
        "object": "authentication_factor", "id": "auth_factor_1", "type": "totp",
        "user_id": "subject-owner", "created_at": "2026-12-01T10:00:00.000Z",
        "totp": {"issuer": "SelectaDJ", "user": "owner@example.test", "secret": SECRET,
                 "qr_code": "data:image/png;base64,AAAA", "uri": f"otpauth://totp/x?secret={SECRET}"}}]
    built.http.app.state.workos = WorkOSClient("test-key", api_base="https://workos.test",
                                               transport=httpx.MockTransport(fake))
    built.fake = fake
    yield built
    built.http.__exit__(None, None, None)


def test_staff_reads_members_mfa_and_who_is_out_of_step(world):
    answer = world.get("/api/admin/staff/workos", "auditor")
    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert SECRET not in answer.text and "qr_code" not in answer.text
    owner = next(m for m in body["members"] if m["user_id"] == "subject-owner")
    assert owner["selecta_user_id"] == world.users["owner"]
    assert owner["roles"] == ["owner"] and owner["mfa"] == {"factors": 1, "types": ["totp"]}
    # the auditor holds a role but no membership: they can't enter the console
    assert [p["user_id"] for p in body["missing"]] == [world.users["auditor"]]
    assert body["mfa"]["staff"] == 1 and body["mfa"]["with_factor"] == 1
    assert ("GET", "/user_management/users/subject-owner/auth_factors") in world.fake.calls


def test_a_role_adds_the_person_and_revoking_the_last_one_removes_them(world):
    made = world.post("/api/admin/staff/roles", user_id=world.users["customer"], role="analyst",
                      reason="new analyst", confirm="customer@example.test")
    assert made.status_code == 201, made.text
    assert made.json()["workos"]["member"] is True
    joined = [m for m in world.fake.memberships.values() if m["user_id"] == "subject-customer"]
    assert [m["status"] for m in joined] == ["active"]
    assert audit_actions(world.engine, action="admin.staff.org_add")
    revoked = world.post(f"/api/admin/staff/roles/{made.json()['id']}/revoke",
                         reason="role no longer needed", confirm="customer@example.test")
    assert revoked.status_code == 200, revoked.text
    assert revoked.json()["workos"] == {"connected": True, "member": False, "changed": True}
    assert joined[0]["status"] == "inactive"
    assert audit_actions(world.engine, action="admin.staff.org_remove")
    # a role again reactivates the old membership rather than making a second
    again = world.post("/api/admin/staff/roles", user_id=world.users["customer"], role="analyst",
                       reason="back again", confirm="customer@example.test")
    assert again.status_code == 201, again.text
    assert [m["status"] for m in world.fake.memberships.values()
            if m["user_id"] == "subject-customer"] == ["active"]


def test_workos_down_never_fails_the_role_change(world):
    world.fake.down = True
    made = world.post("/api/admin/staff/roles", user_id=world.users["customer"], role="analyst",
                      reason="new analyst", confirm="customer@example.test")
    assert made.status_code == 201, made.text
    assert made.json()["workos"]["member"] is False and "WorkOS" in made.json()["workos"]["error"]
    assert world.get("/api/admin/staff/workos").json()["error"].startswith("WorkOS did not")
    world.fake.down = False
    added = world.post("/api/admin/staff/workos/members", user_id=world.users["customer"],
                       reason="WorkOS was down")
    assert added.status_code == 201, added.text
    assert added.json()["member"] is True


def test_members_without_a_role_are_removed_and_staff_are_not(world):
    stray = world.fake.member("subject-customer2", email="customer2@example.test")
    owner = next(k for k, m in world.fake.memberships.items() if m["user_id"] == "subject-owner")
    held = world.post(f"/api/admin/staff/workos/members/{owner}/remove", reason="tidy")
    assert held.status_code in (400, 403), held.text
    gone = world.post(f"/api/admin/staff/workos/members/{stray}/remove", reason="holds no role")
    assert gone.status_code == 200, gone.text
    assert world.fake.memberships[stray]["status"] == "inactive"
    refused = world.post("/api/admin/staff/workos/members", "auditor",
                         user_id=world.users["auditor"], reason="let me in")
    assert refused.status_code == 403


def test_invitations_are_sent_resent_and_revoked_without_their_token(world):
    sent = world.post("/api/admin/staff/workos/invitations", email="New@Example.test",
                      reason="new staff member")
    assert sent.status_code == 201, sent.text
    assert "token" not in sent.json() and "accept_invitation_url" not in sent.json()
    assert world.fake.invitations["invitation_1"]["email"] == "new@example.test"
    assert world.fake.invitations["invitation_1"]["inviter_user_id"] == "subject-owner"
    twice = world.post("/api/admin/staff/workos/invitations", email="new@example.test",
                       reason="again")
    assert twice.status_code == 400
    listed = world.get("/api/admin/staff/workos")
    assert "Z1uX3Rbw" not in listed.text
    assert [i["email"] for i in listed.json()["invitations"]] == ["new@example.test"]
    resent = world.post("/api/admin/staff/workos/invitations/invitation_1/resend", reason="lost")
    assert resent.status_code == 200, resent.text
    revoked = world.post("/api/admin/staff/workos/invitations/invitation_1/revoke", reason="no")
    assert revoked.status_code == 200 and revoked.json()["state"] == "revoked"
    assert world.get("/api/admin/staff/workos").json()["invitations"] == []
    assert world.post("/api/admin/staff/workos/invitations/other/revoke",
                      reason="x").status_code == 404
    assert len(audit_actions(world.engine, action="admin.staff.invite")) == 1


def test_not_connected_says_what_is_missing(world):
    world.http.app.state.workos = None
    body = world.get("/api/admin/staff/workos").json()
    assert body == {"connected": False, "needs": ["SELECTA_WORKOS_API_KEY"],
                    "link": "https://dashboard.workos.com/"}
    made = world.post("/api/admin/staff/roles", user_id=world.users["customer"], role="analyst",
                      reason="new analyst", confirm="customer@example.test")
    assert made.status_code == 201 and made.json()["workos"] == {"connected": False}
