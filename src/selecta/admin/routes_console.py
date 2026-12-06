"""Routes for the redesigned console (doc 07b): change mode, preferences, the customer record,
Billing, System, Staff, Communications, search, and the view-mode middleware.

**View mode is enforced here for every admin write.** A POST, PUT, PATCH or DELETE under
`/api/admin/` from an admin session with no open change window is refused with `view_mode`
before the route runs, whichever team wrote the route. A successful write renews the window.
Entering the console, opening or closing the window, console preferences, dry runs and read-only
measurements are exempt; so are writes to the audit log, which are refused and alerted as
tampering by their own route.
"""

import asyncio
import re
from collections.abc import Callable
from typing import Annotated, Any

from fastapi import Body, Depends, FastAPI, Query, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy.engine import Connection, Engine

from selecta.admin import (
    account_config,
    actions,
    alerts,
    commands,
    console_reads,
    customers,
    http,
    safety,
    stripe_admin,
    todo_list,
    workos_admin,
    workos_staff,
)
from selecta.admin import staff_console as staff
from selecta.authz.check import Actor
from selecta.identity.tokens import Claims
from selecta.persistence import transaction

WRITES = frozenset({"POST", "PUT", "PATCH", "DELETE"})
EXEMPT = re.compile(
    r"^/api/admin/(session(/changes)?|me/preferences/[a-z]+|audit/[^/]+|"
    r"overrides/mass/dry-run|flags/[^/]+/impact|segments/[^/]+/configure/dry-run)$"
)


class Guarded(BaseModel):
    reason: str = Field(default="", max_length=2000)
    version: str | int | None = Field(default=None)
    read_at: float | None = None
    confirm: str | None = Field(default=None, max_length=320)

    def intent(self) -> safety.Intent:
        return safety.Intent(version=str(self.version)[:64] if self.version else None,
                             read_at=self.read_at, confirm=self.confirm)


class NoteBody(Guarded):
    body: str = Field(min_length=1, max_length=4000)


class RoleBody(Guarded):
    user_id: str = Field(min_length=1, max_length=64)
    role: str = Field(min_length=1, max_length=32)
    scope: str = "platform:*"
    expires_at: float | None = None


class OwnerBody(Guarded):
    user_id: str = Field(min_length=1, max_length=64)


class BannerBody(Guarded):
    text: str = Field(min_length=1, max_length=280)
    level: str = Field(default="info", max_length=16)
    starts_at: float | None = None
    ends_at: float | None = None
    dismissable: bool = True


class ExportBody(Guarded):
    actor_id: str | None = Field(default=None, max_length=64)
    action: str | None = Field(default=None, max_length=128)
    result: str | None = Field(default=None, max_length=16)
    since: float | None = None


class CancelBody(Guarded):
    cancel: bool = True


class RefundBody(Guarded):
    amount: int | None = Field(default=None, ge=1, le=10_000_000)
    why: str = Field(default="requested_by_customer", max_length=32)


class PortalBody(Guarded):
    return_url: str = Field(default="https://app.selectadj.app/account/billing", max_length=300,
                            pattern=r"^https://")


class ModeBody(Guarded):
    mode: str = Field(min_length=1, max_length=16)


class SwitchBody(Guarded):
    value: str = Field(min_length=1, max_length=16)


class SegmentBody(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    definition: dict[str, Any]


class SegmentSwitch(Guarded):
    flag_id: str = Field(min_length=1, max_length=128)
    value: str = Field(min_length=1, max_length=16)


class SettingBody(Guarded):
    # None hands the setting back to its environment variable or default
    value: str | float | None = None


class RollBackBody(Guarded):
    to: str = Field(min_length=1, max_length=64)


class StaffMemberBody(Guarded):
    user_id: str = Field(min_length=1, max_length=64)


class InviteBody(Guarded):
    email: str = Field(min_length=3, max_length=254)


class LimitBody(Guarded):
    # None clears the account's own number, so its plan's applies again; a number sent as text
    # is read after the permission check (account_limits.set_limit), which also checks the range
    value: float | str | None = None


def _invalidate_rules(app: FastAPI) -> None:
    """This process sees a flag rule change at once; others within the rule cache's age."""
    cache = getattr(app.state, "flag_rules", None) or getattr(app.state, "rule_cache", None)
    if cache is not None and hasattr(cache, "invalidate"):
        cache.invalidate()


class MassBody(BaseModel):
    workspace_ids: list[str] = Field(min_length=2, max_length=10_000)
    plan_id: str = Field(min_length=1, max_length=32)
    expires_at: float


def _change_window_check(engine: Engine, app: FastAPI, request: Request) -> JSONResponse | None:
    session_id = (request.headers.get(http.HEADER) or "").strip()
    if not session_id:
        return None  # the route answers "enter the admin console" itself
    from selecta.authz import permissions
    from selecta.authz.check import active_assignments
    from selecta.authz.roles import ROLE_PERMISSIONS
    from selecta.identity.schema import privileged_sessions as s

    with transaction(engine) as conn:
        if safety.change_window(conn, session_id) is not None:
            return None
        owner = conn.execute(s.select().with_only_columns(s.c.user_id)
                             .where(s.c.id == session_id)).scalar()
        if owner is None:
            return None  # no such session: the route refuses it in its own words
        held = {p for a in active_assignments(conn, owner) for p in ROLE_PERMISSIONS[a.role]}
        if not any(permissions.get(p).danger > permissions.Danger.READ for p in held):
            # A person who can change nothing is refused by the route's permission check, which
            # names the permission, rather than told to press a button they don't have.
            return None
    return JSONResponse(status_code=403, content={"detail": {
        "code": "view_mode",
        "message": "The console is in view mode. Press Make changes first."}})


def _renew(engine: Engine, request: Request) -> None:
    session_id = (request.headers.get(http.HEADER) or "").strip()
    if not session_id:
        return
    from selecta.identity.schema import privileged_sessions as s

    with transaction(engine) as conn:
        ends = conn.execute(s.select().with_only_columns(s.c.expires_at)
                            .where(s.c.id == session_id)).scalar()
        safety.renew(conn, session_id, ends)


def install_view_mode(app: FastAPI, engine: Engine) -> None:
    @app.middleware("http")
    async def admin_view_mode(request: Request, call_next):
        path = request.url.path
        if (request.method not in WRITES or not path.startswith("/api/admin/")
                or EXEMPT.match(path)):
            return await call_next(request)
        refused = await asyncio.to_thread(_change_window_check, engine, app, request)
        if refused is not None:
            return refused
        response = await call_next(request)
        if response.status_code < 400:
            await asyncio.to_thread(_renew, engine, request)
        return response


def install_routes(app: FastAPI, *, engine: Engine,
                   current_claims: Callable[..., Claims]) -> None:
    SignedIn = Annotated[Claims, Depends(current_claims)]
    install_view_mode(app, engine)

    def run(request: Request, claims: Claims, command: Callable[[Connection, Actor], Any], *,
            workspace_id: str | None = None, self_kind: str = alerts.SELF_APPROVAL) -> Any:
        actor = http.staff_actor(engine, request, claims)
        return http.run(engine, actor, lambda conn: command(conn, actor),
                        workspace_id=workspace_id, self_kind=self_kind)

    # --- change mode and preferences ---------------------------------------------------------

    @app.post("/api/admin/session/changes")
    def admin_open_changes(request: Request, claims: SignedIn):
        def open_(conn: Connection, actor: Actor) -> dict:
            from selecta.authz.check import authorize

            authorize(conn, actor, "platform.dashboard.read")
            return {"changes_until": safety.open_changes(conn, actor)}

        return run(request, claims, open_)

    @app.delete("/api/admin/session/changes")
    def admin_close_changes(request: Request, claims: SignedIn):
        def close(conn: Connection, actor: Actor) -> dict:
            safety.close_changes(conn, actor)
            return {"changes_until": None}

        return run(request, claims, close)

    @app.put("/api/admin/me/preferences/{key}")
    def admin_set_preference(key: str, request: Request, claims: SignedIn,
                             body: Annotated[dict[str, Any] | None, Body()] = None):
        payload = (body or {}).get("value")
        return run(request, claims,
                   lambda conn, actor: staff.set_preference(conn, actor, key, payload))

    @app.get("/api/admin/checklist")
    def admin_checklist(request: Request, claims: SignedIn):
        return {"items": run(request, claims, staff.owner_checklist)}

    # --- search ------------------------------------------------------------------------------

    @app.get("/api/admin/lookup")
    def admin_lookup(request: Request, claims: SignedIn, q: str = Query(default="",
                                                                        max_length=200)):
        return run(request, claims, lambda conn, actor: console_reads.lookup(conn, actor, q))

    # --- customers ---------------------------------------------------------------------------

    @app.get("/api/admin/customers/{user_id}")
    def admin_customer(user_id: str, request: Request, claims: SignedIn):
        return run(request, claims, lambda conn, actor: customers.record(conn, actor, user_id))

    @app.post("/api/admin/customers/{user_id}/sign-out")
    def admin_customer_sign_out(user_id: str, body: Guarded, request: Request,
                                claims: SignedIn):
        return run(request, claims, lambda conn, actor: customers.sign_out_everywhere(
            conn, actor, user_id, reason=body.reason, intent=body.intent()))

    @app.post("/api/admin/customers/{user_id}/notes", status_code=201)
    def admin_customer_note(user_id: str, body: NoteBody, request: Request, claims: SignedIn):
        return run(request, claims, lambda conn, actor: customers.add_note(
            conn, actor, user_id, body=body.body, intent=body.intent()))

    @app.post("/api/admin/customers/{user_id}/delete", status_code=202)
    def admin_customer_delete(user_id: str, body: Guarded, request: Request, claims: SignedIn):
        action = run(request, claims, lambda conn, actor: customers.propose_deletion(
            conn, actor, user_id, reason=body.reason, intent=body.intent()))
        return {"action": actions.action_json(action)}

    @app.get("/api/admin/customers/{user_id}/storage-mode")
    def admin_storage_mode(user_id: str, request: Request, claims: SignedIn):
        return run(request, claims,
                   lambda conn, actor: account_config.storage_mode(conn, actor, user_id))

    @app.put("/api/admin/customers/{user_id}/storage-mode")
    def admin_set_storage_mode(user_id: str, body: ModeBody, request: Request,
                               claims: SignedIn):
        out = run(request, claims, lambda conn, actor: account_config.set_storage_mode(
            conn, actor, user_id, mode=body.mode, reason=body.reason, intent=body.intent()))
        _invalidate_rules(app)
        return out

    @app.get("/api/admin/customers/{user_id}/flags")
    def admin_account_flags(user_id: str, request: Request, claims: SignedIn):
        return run(request, claims,
                   lambda conn, actor: account_config.account_flags(conn, actor, user_id))

    @app.put("/api/admin/customers/{user_id}/flags/{flag_id}")
    def admin_set_account_flag(user_id: str, flag_id: str, body: SwitchBody, request: Request,
                               claims: SignedIn):
        out = run(request, claims, lambda conn, actor: account_config.set_account_flag(
            conn, actor, user_id, flag_id, value=body.value, reason=body.reason,
            intent=body.intent()))
        _invalidate_rules(app)
        return out

    # --- saved segments and bulk configuration (admin.segments) -------------------------------

    @app.get("/api/admin/segments")
    def admin_segments(request: Request, claims: SignedIn):
        from selecta.admin import segments

        return run(request, claims, segments.list_segments)

    @app.post("/api/admin/segments", status_code=201)
    def admin_save_segment(body: SegmentBody, request: Request, claims: SignedIn):
        from selecta.admin import segments

        return run(request, claims, lambda conn, actor: segments.save(
            conn, actor, name=body.name, definition=body.definition))

    @app.post("/api/admin/segments/{segment_id}/archive")
    def admin_archive_segment(segment_id: str, request: Request, claims: SignedIn):
        from selecta.admin import segments

        return run(request, claims,
                   lambda conn, actor: segments.archive(conn, actor, segment_id))

    @app.post("/api/admin/segments/{segment_id}/configure/dry-run")
    def admin_segment_dry_run(segment_id: str, body: SegmentSwitch, request: Request,
                              claims: SignedIn):
        from selecta.admin import segments

        return run(request, claims, lambda conn, actor: segments.configure_dry_run(
            conn, actor, segment_id, flag_id=body.flag_id, value=body.value))

    @app.post("/api/admin/segments/{segment_id}/configure", status_code=202)
    def admin_segment_configure(segment_id: str, body: SegmentSwitch, request: Request,
                                claims: SignedIn):
        from selecta.admin import actions, segments

        action = run(request, claims, lambda conn, actor: segments.propose_configure(
            conn, actor, segment_id, flag_id=body.flag_id, value=body.value,
            reason=body.reason, intent=body.intent()))
        return {"action": actions.action_json(action)}

    # --- settings held in the database (admin.platform_settings) ------------------------------

    @app.get("/api/admin/settings")
    def admin_settings(request: Request, claims: SignedIn):
        from selecta.admin import platform_settings

        return run(request, claims, platform_settings.settings)

    @app.put("/api/admin/settings/{key}")
    def admin_set_setting(key: str, body: SettingBody, request: Request, claims: SignedIn):
        from selecta.admin import platform_settings

        return run(request, claims, lambda conn, actor: platform_settings.set_setting(
            conn, actor, key, value=body.value, reason=body.reason, intent=body.intent()))

    @app.post("/api/admin/settings/{key}/roll-back")
    def admin_roll_back_setting(key: str, body: RollBackBody, request: Request,
                                claims: SignedIn):
        from selecta.admin import platform_settings

        return run(request, claims, lambda conn, actor: platform_settings.roll_back(
            conn, actor, key, to=body.to, reason=body.reason, intent=body.intent()))

    @app.get("/api/support-contact")
    def support_contact():
        """The support address members see. Public: it is printed on every help link."""
        from selecta.admin import platform_settings

        with transaction(engine) as conn:
            return {"email": platform_settings.support_email(conn)}

    # --- one account's own limits (admin.account_limits) -------------------------------------

    @app.get("/api/admin/customers/{user_id}/limits")
    def admin_account_limits(user_id: str, request: Request, claims: SignedIn):
        from selecta.admin import account_limits

        return run(request, claims,
                   lambda conn, actor: account_limits.limits(conn, actor, user_id))

    @app.put("/api/admin/customers/{user_id}/limits/{kind}")
    def admin_set_account_limit(user_id: str, kind: str, body: LimitBody, request: Request,
                                claims: SignedIn):
        from selecta.admin import account_limits

        return run(request, claims, lambda conn, actor: account_limits.set_limit(
            conn, actor, user_id, kind, value=body.value, reason=body.reason,
            intent=body.intent()))

    # --- Stripe, live (admin.stripe_admin) ---------------------------------------------------

    @app.get("/api/admin/customers/{user_id}/stripe")
    def admin_customer_stripe(user_id: str, request: Request, claims: SignedIn):
        return run(request, claims, lambda conn, actor: stripe_admin.live(conn, actor, user_id))

    @app.post("/api/admin/customers/{user_id}/stripe/subscriptions/{sub_id}/cancel-at-period-end")
    def admin_sub_cancel_later(user_id: str, sub_id: str, body: CancelBody, request: Request,
                               claims: SignedIn):
        return run(request, claims, lambda conn, actor: stripe_admin.set_cancel_at_period_end(
            conn, actor, user_id, sub_id, cancel=body.cancel, reason=body.reason,
            intent=body.intent()))

    @app.post("/api/admin/customers/{user_id}/stripe/subscriptions/{sub_id}/cancel-now")
    def admin_sub_cancel_now(user_id: str, sub_id: str, body: Guarded, request: Request,
                             claims: SignedIn):
        return run(request, claims, lambda conn, actor: stripe_admin.cancel_now(
            conn, actor, user_id, sub_id, reason=body.reason, intent=body.intent()))

    @app.post("/api/admin/customers/{user_id}/stripe/invoices/{invoice_id}/retry")
    def admin_invoice_retry(user_id: str, invoice_id: str, body: Guarded, request: Request,
                            claims: SignedIn):
        return run(request, claims, lambda conn, actor: stripe_admin.retry_invoice(
            conn, actor, user_id, invoice_id, reason=body.reason, intent=body.intent()))

    @app.post("/api/admin/customers/{user_id}/stripe/invoices/{invoice_id}/refund")
    def admin_invoice_refund(user_id: str, invoice_id: str, body: RefundBody, request: Request,
                             claims: SignedIn):
        return run(request, claims, lambda conn, actor: stripe_admin.refund(
            conn, actor, user_id, invoice_id, amount=body.amount, why=body.why,
            reason=body.reason, intent=body.intent()))

    @app.get("/api/admin/customers/{user_id}/sign-ins")
    def admin_sign_ins(user_id: str, request: Request, claims: SignedIn):
        workos = getattr(app.state, "workos", None)
        return run(request, claims,
                   lambda conn, actor: workos_admin.sign_ins(conn, actor, user_id, workos))

    @app.post("/api/admin/customers/{user_id}/sign-ins/{session_id}/revoke")
    def admin_revoke_sign_in(user_id: str, session_id: str, body: Guarded, request: Request,
                             claims: SignedIn):
        workos = getattr(app.state, "workos", None)
        return run(request, claims, lambda conn, actor: workos_admin.revoke_sign_in(
            conn, actor, user_id, session_id, workos, reason=body.reason, intent=body.intent()))

    @app.post("/api/admin/customers/{user_id}/portal-link")
    def admin_portal_link(user_id: str, body: PortalBody, request: Request, claims: SignedIn):
        return run(request, claims, lambda conn, actor: stripe_admin.portal_link(
            conn, actor, user_id, return_url=body.return_url, reason=body.reason,
            intent=body.intent()))

    @app.post("/api/admin/customers/{user_id}/{command}")
    def admin_customer_command(user_id: str, command: str, body: Guarded, request: Request,
                               claims: SignedIn):
        do = {"suspend": commands.suspend_account, "restore": commands.restore_account}.get(
            command)
        if do is None:
            return JSONResponse(status_code=404, content={"detail": {"code": "unknown_command"}})
        return run(request, claims, lambda conn, actor: do(
            conn, actor, user_id, reason=body.reason, intent=body.intent()))

    @app.post("/api/admin/overrides/mass/dry-run")
    def admin_mass_dry_run(body: MassBody, request: Request, claims: SignedIn):
        return run(request, claims, lambda conn, actor: commands.mass_override_dry_run(
            conn, actor, workspace_ids=body.workspace_ids, plan_id=body.plan_id,
            expires_at=body.expires_at))

    # --- billing and system --------------------------------------------------------------------

    @app.get("/api/admin/billing")
    def admin_billing(request: Request, claims: SignedIn, view: str = "reconciliation",
                      limit: int = Query(default=50, ge=1, le=50)):
        return run(request, claims, lambda conn, actor: console_reads.billing(
            conn, actor, view=view, limit=limit))

    @app.get("/api/admin/system")
    def admin_system(request: Request, claims: SignedIn):
        return run(request, claims, console_reads.system)

    @app.get("/api/admin/todo")
    def admin_todo(request: Request, claims: SignedIn,
                   status: str = Query(default="", max_length=16),
                   area: str = Query(default="", max_length=32),
                   who: str = Query(default="", max_length=16),
                   q: str = Query(default="", max_length=200)):
        # admin.todo_page: the repo's docs/todo items, read only
        return run(request, claims, lambda conn, actor: todo_list.todo(
            conn, actor, status=status, area=area, who=who, q=q))

    # --- staff ---------------------------------------------------------------------------------

    @app.get("/api/admin/staff")
    def admin_staff(request: Request, claims: SignedIn):
        def read(conn: Connection, actor: Actor) -> dict:
            return {"staff": staff.staff_list(conn, actor),
                    "sessions": staff.sessions(conn, actor)}

        return run(request, claims, read)

    def staff_org() -> workos_staff.Org:
        return workos_staff.Org(getattr(app.state, "workos", None),
                                getattr(app.state, "staff_organization_id", "") or "")

    @app.post("/api/admin/staff/roles", status_code=201)
    def admin_staff_assign(body: RoleBody, request: Request, claims: SignedIn):
        def assign(conn: Connection, actor: Actor) -> dict:
            made = staff.assign_role(
                conn, actor, user_id=body.user_id, role=body.role, scope=body.scope,
                reason=body.reason, expires_at=body.expires_at, intent=body.intent())
            # admin.workos_staff: giving a role also adds them to the WorkOS staff organization
            return {**made, "workos": workos_staff.after_assign(
                conn, actor, staff_org(), body.user_id, body.reason)}

        return run(request, claims, assign, self_kind=alerts.ESCALATION)

    @app.post("/api/admin/staff/roles/{assignment_id}/revoke")
    def admin_staff_revoke(assignment_id: str, body: Guarded, request: Request,
                           claims: SignedIn):
        def revoke(conn: Connection, actor: Actor) -> dict:
            done = staff.revoke_role(conn, actor, assignment_id, reason=body.reason,
                                     intent=body.intent())
            # admin.workos_staff: their last role going takes them out of the organization
            return {**done, "workos": workos_staff.after_revoke(
                conn, actor, staff_org(), done["user_id"], body.reason)}

        return run(request, claims, revoke, self_kind=alerts.ESCALATION)

    # --- the WorkOS staff organization (admin.workos_staff) -----------------------------------

    @app.get("/api/admin/staff/workos")
    def admin_staff_workos(request: Request, claims: SignedIn):
        return run(request, claims,
                   lambda conn, actor: workos_staff.organization(conn, actor, staff_org()))

    @app.post("/api/admin/staff/workos/members", status_code=201)
    def admin_staff_workos_add(body: StaffMemberBody, request: Request, claims: SignedIn):
        return run(request, claims, lambda conn, actor: workos_staff.add_member(
            conn, actor, staff_org(), body.user_id, reason=body.reason, intent=body.intent()))

    @app.post("/api/admin/staff/workos/members/{membership_id}/remove")
    def admin_staff_workos_remove(membership_id: str, body: Guarded, request: Request,
                                  claims: SignedIn):
        return run(request, claims, lambda conn, actor: workos_staff.remove_member(
            conn, actor, staff_org(), membership_id, reason=body.reason, intent=body.intent()))

    @app.post("/api/admin/staff/workos/invitations", status_code=201)
    def admin_staff_workos_invite(body: InviteBody, request: Request, claims: SignedIn):
        return run(request, claims, lambda conn, actor: workos_staff.invite(
            conn, actor, staff_org(), body.email, reason=body.reason, intent=body.intent()))

    def invitation(request: Request, claims: Claims, invitation_id: str, verb: str,
                   body: Guarded) -> Any:
        return run(request, claims, lambda conn, actor: workos_staff.change_invitation(
            conn, actor, staff_org(), invitation_id, verb, reason=body.reason,
            intent=body.intent()))

    @app.post("/api/admin/staff/workos/invitations/{invitation_id}/resend")
    def admin_staff_workos_resend(invitation_id: str, body: Guarded, request: Request,
                                  claims: SignedIn):
        return invitation(request, claims, invitation_id, "resend", body)

    @app.post("/api/admin/staff/workos/invitations/{invitation_id}/revoke")
    def admin_staff_workos_revoke(invitation_id: str, body: Guarded, request: Request,
                                  claims: SignedIn):
        return invitation(request, claims, invitation_id, "revoke", body)

    @app.post("/api/admin/staff/owners", status_code=202)
    def admin_staff_owner(body: OwnerBody, request: Request, claims: SignedIn):
        action = run(request, claims, lambda conn, actor: staff.propose_owner(
            conn, actor, user_id=body.user_id, reason=body.reason, intent=body.intent()),
            self_kind=alerts.ESCALATION)
        return {"action": actions.action_json(action)}

    @app.post("/api/admin/staff/sessions/{session_id}/end")
    def admin_staff_end_session(session_id: str, body: Guarded, request: Request,
                                claims: SignedIn):
        return run(request, claims, lambda conn, actor: staff.end_session(
            conn, actor, session_id, reason=body.reason, intent=body.intent()))

    @app.post("/api/admin/alerts/{alert_id}/acknowledge")
    def admin_ack_alert(alert_id: str, request: Request, claims: SignedIn):
        return run(request, claims,
                   lambda conn, actor: staff.acknowledge_alert(conn, actor, alert_id))

    @app.post("/api/admin/audit-export")
    def admin_audit_export(body: ExportBody, request: Request, claims: SignedIn):
        text = run(request, claims, lambda conn, actor: staff.export_audit(
            conn, actor, actor_id=body.actor_id, action=body.action, result=body.result,
            since=body.since, intent=body.intent()))
        return Response(text, media_type="text/csv", headers={
            "Content-Disposition": 'attachment; filename="selectadj-audit.csv"'})

    # --- communications ------------------------------------------------------------------------

    @app.get("/api/admin/banners")
    def admin_banners(request: Request, claims: SignedIn):
        return run(request, claims, staff.banners)

    @app.post("/api/admin/banners", status_code=201)
    def admin_publish_banner(body: BannerBody, request: Request, claims: SignedIn):
        def publish(conn: Connection, actor: Actor) -> dict:
            from selecta.persistence import db_now

            return staff.publish_banner(
                conn, actor, text=body.text, level=body.level,
                starts_at=body.starts_at or db_now(conn), ends_at=body.ends_at,
                dismissable=body.dismissable, intent=body.intent())

        return run(request, claims, publish)

    @app.post("/api/admin/banners/{banner_id}/end")
    def admin_end_banner(banner_id: str, body: Guarded, request: Request, claims: SignedIn):
        return run(request, claims, lambda conn, actor: staff.end_banner(
            conn, actor, banner_id, intent=body.intent()))

    @app.get("/api/status-banner")
    def status_banner():
        """The banner every signed-in customer sees. Public: it holds nothing private."""
        with transaction(engine) as conn:
            return {"banner": staff.current_banner(conn)}


__all__ = ["Guarded", "install_routes", "install_view_mode"]
