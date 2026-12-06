"""The local identity provider's staff organization calls (development only, T-20261124-911c).

The console's Staff page reads the WorkOS staff organization (`admin.workos_staff`); locally it
reads this instead, shaped like WorkOS's API reference: organization memberships (the store's
`staff` table: active when present; a deactivated membership leaves the table, and adding the
person again makes a new one), invitations
(kept in memory, no mail sent) and each member's authentication factors (staff sign in under
the organization's MFA policy here, so each has one TOTP factor; never a secret).
"""

from __future__ import annotations

import secrets
import time
from collections.abc import Callable
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from selecta.devstack.identity_store import IdentityStore, iso
from selecta.devstack.settings import STAFF_ORGANIZATION_ID

BASE = "/user_management"
PREFIX = "om_local_"


def _listed(data: list[dict[str, Any]]) -> dict[str, Any]:
    return {"object": "list", "data": data, "list_metadata": {"before": None, "after": None}}


def add_staff_routes(app: FastAPI, store: IdentityStore, authorised: Callable[[Request], bool],
                     refused: Callable[[], JSONResponse]) -> None:
    invitations: dict[str, dict[str, Any]] = {}

    def membership(person_id: str, created_at: float, status: str = "active") -> dict:
        person = store.person(person_id)
        return {"object": "organization_membership", "id": PREFIX + person_id,
                "user_id": person_id, "organization_id": STAFF_ORGANIZATION_ID,
                "status": status, "role": {"slug": "member"}, "created_at": iso(created_at),
                "updated_at": iso(created_at),
                "user": person.as_workos() if person is not None else None}

    def missing(what: str) -> JSONResponse:
        return JSONResponse({"message": f"{what} not found"}, status_code=404)

    @app.get(BASE + "/organization_memberships")
    def list_memberships(request: Request):
        if not authorised(request):
            return refused()
        if request.query_params.get("organization_id") != STAFF_ORGANIZATION_ID:
            return _listed([])
        # only active memberships are kept here; WorkOS also returns only those by default
        if request.query_params.get("statuses", "active") != "active":
            return _listed([])
        return _listed([membership(pid, at) for pid, at in store.staff()])

    @app.post(BASE + "/organization_memberships", status_code=201)
    async def create_membership(request: Request):
        if not authorised(request):
            return refused()
        body = await request.json()
        person_id = str(body.get("user_id", ""))
        if body.get("organization_id") != STAFF_ORGANIZATION_ID or store.person(person_id) is None:
            return missing("User")
        store.mark_staff(person_id)
        return membership(person_id, time.time())

    @app.put(BASE + "/organization_memberships/{membership_id}/{verb}")
    def change_membership(membership_id: str, verb: str, request: Request):
        if not authorised(request):
            return refused()
        person_id = membership_id.removeprefix(PREFIX)
        if verb not in ("deactivate", "reactivate") or store.person(person_id) is None:
            return missing("Organization membership")
        if verb == "reactivate":
            store.mark_staff(person_id)
            return membership(person_id, time.time())
        store.unmark_staff(person_id)
        return membership(person_id, time.time(), "inactive")

    @app.get(BASE + "/users/{user_id}/auth_factors")
    def auth_factors(user_id: str, request: Request):
        if not authorised(request):
            return refused()
        found = dict(store.staff()).get(user_id)
        if found is None:
            return _listed([])
        return _listed([{"object": "authentication_factor", "id": f"auth_factor_{user_id}",
                         "type": "totp", "user_id": user_id, "created_at": iso(found),
                         "updated_at": iso(found)}])

    def invitation(row: dict[str, Any]) -> dict[str, Any]:
        return {"object": "invitation", **row, "organization_id": STAFF_ORGANIZATION_ID}

    @app.get(BASE + "/invitations")
    def list_invitations(request: Request):
        if not authorised(request):
            return refused()
        if request.query_params.get("organization_id") != STAFF_ORGANIZATION_ID:
            return _listed([])
        return _listed([invitation(row) for row in invitations.values()])

    @app.post(BASE + "/invitations", status_code=201)
    async def send_invitation(request: Request):
        if not authorised(request):
            return refused()
        body = await request.json()
        now = time.time()
        row = {"id": "invitation_" + secrets.token_hex(6), "email": str(body.get("email", "")),
               "state": "pending", "role_slug": "member", "created_at": iso(now),
               "expires_at": iso(now + int(body.get("expires_in_days") or 7) * 86_400)}
        invitations[row["id"]] = row
        return invitation(row)

    @app.post(BASE + "/invitations/{invitation_id}/{verb}")
    def change_invitation(invitation_id: str, verb: str, request: Request):
        if not authorised(request):
            return refused()
        row = invitations.get(invitation_id)
        if row is None or verb not in ("resend", "revoke"):
            return missing("Invitation")
        if verb == "revoke":
            row["state"] = "revoked"
        return invitation(row)


__all__ = ["add_staff_routes"]
