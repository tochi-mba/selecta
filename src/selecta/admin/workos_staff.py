"""The WorkOS staff organization from the console (doc 07b, T-20261124-911c).

To enter the console a person needs a staff role here and an active membership of the WorkOS
staff organization (`SELECTA_STAFF_ORGANIZATION_ID`), whose sign-in policy requires MFA. The
calls were checked against WorkOS's API reference (organization memberships, invitations, a
user's authentication factors). With WorkOS connected and `admin.workos_staff` on:

- Staff and security, Staff reads the organization live: every membership with the SelectaDJ
  account it belongs to, whether that person holds an active role, and their MFA factors (type
  and date only, never a secret); the open invitations (never their token or accept link); and
  who is out of step: staff with a role but no active membership (they can't enter the console)
  and members with no role.
- Giving a role adds the person to the organization (a new membership, or their old one
  reactivated); revoking their last role deactivates it (WorkOS keeps the record, so adding them
  again reactivates it). Neither ever fails the role change: if WorkOS does not answer, the
  answer says so and the page offers the same step as a button.
- Staff add a staff member to the organization, remove a member who holds no role, and send,
  resend or revoke an invitation for someone without a SelectaDJ account yet. Each is Careful
  (`security.roles.assign`) and in the audit log.
- System says how many staff have a second factor.

The organization's MFA policy itself is set in the WorkOS dashboard (Authentication,
Multi-Factor Auth): WorkOS's API has no call that reads or sets it.

Off, or WorkOS not connected: the Staff page gives the manual steps in the WorkOS dashboard, and
giving or revoking a role touches only SelectaDJ.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

import sqlalchemy as sa
from sqlalchemy.engine import Connection

from selecta.admin import safety
from selecta.admin.http import CommandRefused
from selecta.authz.check import Actor, authorize
from selecta.authz.schema import role_assignments
from selecta.authz.scopes import ResourceRef
from selecta.identity.schema import users
from selecta.identity.workos import WorkOSClient, WorkOSError
from selecta.persistence import db_now

FLAG = "admin.workos_staff"
MFA_LOOKUPS = 100
STAFF = ResourceRef("role_assignment", None)
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
DASHBOARD = "https://dashboard.workos.com/"


@dataclass(frozen=True)
class Org:
    """The WorkOS client and the staff organization's id, as the app was started with."""

    client: WorkOSClient | None
    organization_id: str

    @property
    def connected(self) -> bool:
        return self.client is not None and bool(self.organization_id)


def enabled() -> bool:
    from selecta import flags

    try:
        return flags.on(FLAG)
    except KeyError:
        return False


def _problem(problem: Exception) -> str:
    return f"WorkOS did not answer as expected ({type(problem).__name__})."


def _not_connected(org: Org) -> dict[str, Any]:
    needs = [name for name, ok in (("SELECTA_WORKOS_API_KEY", org.client is not None),
                                   ("SELECTA_STAFF_ORGANIZATION_ID", bool(org.organization_id)))
             if not ok]
    return {"connected": False, "needs": needs, "link": DASHBOARD}


def _connected(org: Org) -> WorkOSClient:
    if not org.connected or org.client is None:
        raise CommandRefused(503, "not_connected", "WorkOS is not connected.")
    return org.client


def _staff(conn: Connection) -> dict[str, dict[str, Any]]:
    """SelectaDJ accounts with an active staff role, by WorkOS user id."""
    now = db_now(conn)
    t = role_assignments
    rows = conn.execute(
        sa.select(t.c.user_id, t.c.role, users.c.email, users.c.auth_subject)
        .select_from(t.join(users, users.c.id == t.c.user_id))
        .where(t.c.revoked_at.is_(None), users.c.deleted_at.is_(None),
               sa.or_(t.c.expires_at.is_(None), t.c.expires_at > now))
        .order_by(users.c.email, t.c.role)).mappings()
    out: dict[str, dict[str, Any]] = {}
    for row in rows:
        person = out.setdefault(row["auth_subject"], {"user_id": row["user_id"],
                                                      "email": row["email"], "roles": []})
        if row["role"] not in person["roles"]:
            person["roles"].append(row["role"])
    return out


def _subject(conn: Connection, user_id: str) -> str | None:
    return conn.execute(sa.select(users.c.auth_subject).where(
        users.c.id == user_id, users.c.deleted_at.is_(None))).scalar()


def _accounts(conn: Connection, subjects: list[str]) -> dict[str, tuple[str, str | None]]:
    if not subjects:
        return {}
    rows = conn.execute(sa.select(users.c.auth_subject, users.c.id, users.c.email).where(
        users.c.auth_subject.in_(subjects), users.c.deleted_at.is_(None))).all()
    return {subject: (user_id, email) for subject, user_id, email in rows}


def _mfa(client: WorkOSClient, subject: str) -> dict[str, Any]:
    try:
        factors = client.list_auth_factors(subject)
    except WorkOSError as problem:
        return {"error": _problem(problem)}
    return {"factors": len(factors), "types": sorted({f["type"] for f in factors if f["type"]})}


def organization(conn: Connection, actor: Actor, org: Org) -> dict[str, Any]:
    """The staff organization now: members with their MFA, open invitations, who is out of step."""
    authorize(conn, actor, "security.audit.read", STAFF)
    if not org.connected or org.client is None:
        return _not_connected(org)
    client = org.client
    try:
        members = client.list_memberships(org.organization_id)
        invitations = client.list_invitations(org.organization_id)
    except WorkOSError as problem:
        return {"connected": True, "organization_id": org.organization_id,
                "error": _problem(problem)}
    staff = _staff(conn)
    accounts = _accounts(conn, [m["user_id"] for m in members if m["user_id"]])
    mine = _subject(conn, actor.user_id)
    out, lookups = [], 0
    for member in members:
        subject = member["user_id"] or ""
        account = accounts.get(subject)
        person = staff.get(subject)
        mfa = None
        if member["status"] == "active" and lookups < MFA_LOOKUPS:
            lookups += 1
            mfa = _mfa(client, subject)
        out.append({**member, "email": member["email"] or (account[1] if account else None),
                    "selecta_user_id": account[0] if account else None,
                    "roles": person["roles"] if person else [], "staff": person is not None,
                    "you": bool(mine) and subject == mine, "mfa": mfa})
    active = {m["user_id"] for m in out if m["status"] == "active"}
    missing = [{"user_id": p["user_id"], "email": p["email"], "roles": p["roles"]}
               for subject, p in staff.items() if subject not in active]
    staff_members = [m for m in out if m["status"] == "active" and m["staff"]]
    return {
        "connected": True, "organization_id": org.organization_id, "members": out,
        "invitations": [i for i in invitations if i["state"] == "pending"],
        "missing": missing,
        "no_role": sum(1 for m in out if m["status"] == "active" and not m["staff"]),
        "mfa": {"staff": len(staff_members),
                "with_factor": sum(1 for m in staff_members if (m["mfa"] or {}).get("factors")),
                "policy": "Set in the WorkOS dashboard: Authentication, Multi-Factor Auth."},
    }


def _membership(client: WorkOSClient, org: Org, subject: str) -> dict[str, Any] | None:
    found = [m for m in client.list_memberships(org.organization_id) if m["user_id"] == subject]
    return next((m for m in found if m["status"] == "active"), found[0] if found else None)


def _join(client: WorkOSClient, org: Org, subject: str) -> dict[str, Any]:
    found = _membership(client, org, subject)
    if found and found["status"] in ("active", "pending"):
        return {"member": found["status"] == "active", "status": found["status"],
                "membership_id": found["id"], "changed": False}
    done = (client.set_membership_active(found["id"], True) if found
            else client.create_membership(org.organization_id, subject))
    return {"member": done["status"] == "active", "status": done["status"],
            "membership_id": done["id"], "changed": True}


def _still_staff(conn: Connection, user_id: str) -> bool:
    now = db_now(conn)
    t = role_assignments
    return conn.execute(sa.select(sa.func.count()).where(
        t.c.user_id == user_id, t.c.revoked_at.is_(None),
        sa.or_(t.c.expires_at.is_(None), t.c.expires_at > now))).scalar_one() > 0


def after_assign(conn: Connection, actor: Actor, org: Org, user_id: str,
                 reason: str) -> dict[str, Any] | None:
    """Giving a role adds the person to the staff organization; never fails the role change."""
    if not enabled():
        return None
    if not org.connected or org.client is None:
        return {"connected": False}
    subject = _subject(conn, user_id)
    if not subject:
        return {"connected": True, "member": False, "error": "This account has no WorkOS user."}
    try:
        done = _join(org.client, org, subject)
    except WorkOSError as problem:
        return {"connected": True, "member": False, "error": _problem(problem)}
    if done["changed"]:
        safety.record(conn, actor, "staff.org_add", resource_type="workos_membership",
                      resource_id=done["membership_id"], workspace_id=None, reason=reason,
                      user_id=user_id, via="role.assign")
    return {"connected": True, **done}


def after_revoke(conn: Connection, actor: Actor, org: Org, user_id: str,
                 reason: str) -> dict[str, Any] | None:
    """Revoking someone's last role deactivates their staff organization membership."""
    if not enabled():
        return None
    if not org.connected or org.client is None:
        return {"connected": False}
    if _still_staff(conn, user_id):
        return {"connected": True, "member": True, "still_staff": True}
    subject = _subject(conn, user_id)
    if not subject:
        return {"connected": True, "member": False}
    try:
        found = _membership(org.client, org, subject)
        if not found or found["status"] != "active":
            return {"connected": True, "member": False, "changed": False}
        org.client.set_membership_active(found["id"], False)
    except WorkOSError as problem:
        return {"connected": True, "member": True, "error": _problem(problem)}
    safety.record(conn, actor, "staff.org_remove", resource_type="workos_membership",
                  resource_id=found["id"], workspace_id=None, reason=reason, user_id=user_id,
                  via="role.revoke")
    return {"connected": True, "member": False, "changed": True}


def _email(conn: Connection, user_id: str) -> str | None:
    return conn.execute(sa.select(users.c.email).where(users.c.id == user_id)).scalar()


def _reason(reason: str) -> str:
    if not reason.strip():
        raise ValueError("Every admin command needs a reason.")
    return reason.strip()


def add_member(conn: Connection, actor: Actor, org: Org, user_id: str, *, reason: str,
               intent: safety.Intent) -> dict[str, Any]:
    """Add a staff member (who holds a role) to the staff organization."""
    reason = _reason(reason)
    authorize(conn, actor, "security.roles.assign", ResourceRef("role_assignment", user_id))
    client = _connected(org)
    if not _still_staff(conn, user_id):
        raise ValueError("Only someone with a staff role joins the staff organization: give "
                         "them a role, which adds them.")
    subject = _subject(conn, user_id)
    if not subject:
        raise LookupError("This account has no WorkOS user.")
    safety.guard(conn, actor, "staff.org_add", intent, target=_email(conn, user_id))
    try:
        done = _join(client, org, subject)
    except WorkOSError as problem:
        raise CommandRefused(502, "workos_unavailable", _problem(problem)) from problem
    if done["changed"]:
        safety.record(conn, actor, "staff.org_add", resource_type="workos_membership",
                      resource_id=done["membership_id"], workspace_id=None, reason=reason,
                      user_id=user_id)
    return done


def remove_member(conn: Connection, actor: Actor, org: Org, membership_id: str, *, reason: str,
                  intent: safety.Intent) -> dict[str, Any]:
    """Deactivate a membership whose person holds no staff role (revoking a role does the rest)."""
    reason = _reason(reason)
    authorize(conn, actor, "security.roles.assign", STAFF)
    client = _connected(org)
    try:
        found = next((m for m in client.list_memberships(org.organization_id)
                      if m["id"] == membership_id), None)
    except WorkOSError as problem:
        raise CommandRefused(502, "workos_unavailable", _problem(problem)) from problem
    if found is None:
        raise LookupError("That membership isn't in the staff organization.")
    subject = found["user_id"] or ""
    if subject and subject == _subject(conn, actor.user_id):
        raise CommandRefused(403, "self_change", "You can't remove yourself from the staff "
                                                 "organization.")
    if subject in _staff(conn):
        raise ValueError("They still hold a staff role: revoke it on Staff, which removes them.")
    if found["status"] != "active":
        return {"member": False, "membership_id": membership_id, "changed": False}
    safety.guard(conn, actor, "staff.org_remove", intent, target=found["email"])
    try:
        client.set_membership_active(membership_id, False)
    except WorkOSError as problem:
        raise CommandRefused(502, "workos_unavailable", _problem(problem)) from problem
    safety.record(conn, actor, "staff.org_remove", resource_type="workos_membership",
                  resource_id=membership_id, workspace_id=None, reason=reason)
    return {"member": False, "membership_id": membership_id, "changed": True}


def invite(conn: Connection, actor: Actor, org: Org, email: str, *, reason: str,
           intent: safety.Intent) -> dict[str, Any]:
    """Invite someone without a SelectaDJ account yet to the staff organization."""
    reason = _reason(reason)
    authorize(conn, actor, "security.roles.assign", STAFF)
    client = _connected(org)
    email = email.strip().lower()
    if not EMAIL.match(email) or len(email) > 254:
        raise ValueError("An invitation goes to one email address.")
    safety.guard(conn, actor, "staff.invite", intent, target=email)
    try:
        if any(i["state"] == "pending" and (i["email"] or "").lower() == email
               for i in client.list_invitations(org.organization_id)):
            raise ValueError("That address already has an open invitation: resend it instead.")
        made = client.send_invitation(org.organization_id, email,
                                      inviter_user_id=_subject(conn, actor.user_id))
    except WorkOSError as problem:
        raise CommandRefused(502, "workos_unavailable", _problem(problem)) from problem
    safety.record(conn, actor, "staff.invite", resource_type="workos_invitation",
                  resource_id=made["id"], workspace_id=None, reason=reason)
    return made


def change_invitation(conn: Connection, actor: Actor, org: Org, invitation_id: str, verb: str, *,
                      reason: str, intent: safety.Intent) -> dict[str, Any]:
    """Resend or revoke one of the staff organization's open invitations."""
    if verb not in ("resend", "revoke"):
        raise ValueError("An invitation is resent or revoked.")
    reason = _reason(reason)
    authorize(conn, actor, "security.roles.assign", STAFF)
    client = _connected(org)
    action = f"staff.invite_{verb}"
    try:
        found = next((i for i in client.list_invitations(org.organization_id)
                      if i["id"] == invitation_id), None)
        if found is None:
            raise LookupError("That invitation isn't the staff organization's.")
        if found["state"] != "pending":
            raise ValueError(f"That invitation is {found['state']}, not open.")
        safety.guard(conn, actor, action, intent, target=found["email"])
        done = (client.resend_invitation(invitation_id) if verb == "resend"
                else client.revoke_invitation(invitation_id))
    except WorkOSError as problem:
        raise CommandRefused(502, "workos_unavailable", _problem(problem)) from problem
    safety.record(conn, actor, action, resource_type="workos_invitation",
                  resource_id=invitation_id, workspace_id=None, reason=reason)
    return done


__all__ = ["FLAG", "Org", "add_member", "after_assign", "after_revoke", "change_invitation",
           "invite", "organization", "remove_member"]
