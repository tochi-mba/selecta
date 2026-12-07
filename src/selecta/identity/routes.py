"""The cloud API's identity routes: onboarding, signing out, deletion, WorkOS webhooks, admin entry.

`principal_or_refusal()` is the per-request check of §7A.3 after the token itself is verified.
Each refusal has its own code so the site can say the right thing:

| Code | Status | Meaning |
|---|---|---|
| `session_revoked` | 401 | The session was signed out (by `sid` or the cut-off) |
| `not_onboarded` | 409 | Signed in, but no Selecta account yet: only onboarding is allowed |
| `account_deleting` | 403 | The account is being deleted (30-day recovery window) |
| `account_suspended` | 403 | Suspended by staff, and the request would change or process data |
| `workspace_not_found` | 404 | `X-Workspace-ID` names a workspace the user isn't in (or none) |

The workspace refusal is a 404 `workspace_not_found`, so naming another account's workspace
looks exactly like naming one that doesn't exist (the tenant isolation tests rely on this).

A suspended account is read-only (§7A.6, §16): it may read its own data and export it, sign out
and delete itself, and nothing else. That is decided here, once, rather than route by route:
`api_cloud` records each request's method in `REQUEST_METHOD`, and a GET or HEAD resolves for a
suspended account while any other method is refused. Signing out everywhere and deleting the
account pass `allow_suspended=True` explicitly. Outside a request nothing is recorded, so the
check is strict. Starlette copies the context into the worker thread that runs a sync handler,
so the method is visible there too (a test proves it).

Onboarding reads the email and its verified status from the WorkOS user found by the token's
subject, never from the token. Without a WorkOS client (local development and tests that don't
need WorkOS) it falls back to the token's claims. Production can't get there: settings read from
the environment refuse to load without the WorkOS API key and webhook secret, and they also set
`require_workos`, which answers 503 rather than ever trusting the token for this.
"""

import logging
from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.engine import Engine
from starlette.concurrency import run_in_threadpool

from selecta.admin import state as emergency_state
from selecta.authz.errors import LastOwner
from selecta.billing import plans
from selecta.identity import (
    accounts,
    privileged,
    request_scope,
    sessions,
    workos_events,
    workos_signature,
)
from selecta.identity.tokens import Claims
from selecta.identity.workos import WorkOSClient, WorkOSError, WorkOSNotFound
from selecta.persistence import transaction
from selecta.usage import quota

logger = logging.getLogger(__name__)
MAX_WEBHOOK_BYTES = 1_000_000
# Methods that only read, and the request's method: kept in `request_scope` (one place).
SAFE_METHODS = request_scope.SAFE_METHODS
REQUEST_METHOD = request_scope.REQUEST_METHOD
request_method = request_scope.request_method


class ProblemReport(BaseModel):
    reference: str = Field(pattern=r"^R-[A-Z0-9]{4}-[A-Z0-9]{4}$")
    kind: str = Field(pattern="^(page_crash|stale_build)$")
    where: str = Field(default="", max_length=200)
    build: str = Field(default="", max_length=80)


class WorkspaceNameRequest(BaseModel):
    name: str = Field(min_length=1, max_length=60)


class OnboardingRequest(BaseModel):
    age_confirmed: bool = Field(
        description="The signed-in person confirms they meet the minimum account age."
    )
    timezone: str = "UTC"


def refusal(error: accounts.IdentityError) -> HTTPException:
    """The HTTP answer for an identity check that failed."""
    if isinstance(error, accounts.SessionRevoked):
        return HTTPException(
            status_code=401,
            detail={"code": "session_revoked", "message": "You were signed out. Sign in again."},
            headers={"WWW-Authenticate": "Bearer"},
        )
    if isinstance(error, accounts.NotProvisioned):
        return HTTPException(
            status_code=409,
            detail={"code": "not_onboarded", "message": "Finish account setup first."},
        )
    if isinstance(error, accounts.AccountDeleted):
        return HTTPException(
            status_code=403,
            detail={"code": "account_deleting", "message": "This account is being deleted."},
        )
    if isinstance(error, accounts.AccountSuspended):
        return HTTPException(
            status_code=403,
            detail={"code": "account_suspended", "message": "This account is suspended."},
        )
    if isinstance(error, accounts.NotAMember):
        return HTTPException(status_code=404, detail={"code": "workspace_not_found"})
    return HTTPException(status_code=403, detail={"code": "identity_refused"})


def principal_or_refusal(
    engine: Engine,
    claims: Claims,
    workspace_id: str | None = None,
    *,
    allow_suspended: bool | None = None,
) -> accounts.Principal:
    """`resolve_principal`, answering each refusal with its own code (see the module notes).

    `allow_suspended` defaults to whether this request only reads (GET or HEAD).
    """
    if allow_suspended is None:
        allow_suspended = request_method() in SAFE_METHODS
    # The account middleware resolved this request's principal already (suspended allowed);
    # reuse it and apply the suspension refusal here, where the route asks for it.
    kept = request_scope.principal_for(claims, workspace_id)
    if kept is not None:
        if kept.user.suspended_at is not None and not allow_suspended:
            raise refusal(accounts.AccountSuspended("this account is suspended"))
        return kept
    with transaction(engine) as conn:
        try:
            return accounts.resolve_principal(
                conn, claims, workspace_id, allow_suspended=allow_suspended
            )
        except accounts.IdentityError as error:
            raise refusal(error) from error


def _unavailable(message: str = "Sign-in is temporarily unavailable.") -> HTTPException:
    return HTTPException(
        status_code=503, detail={"code": "identity_unavailable", "message": message}
    )


def install_routes(
    app: FastAPI,
    *,
    engine: Engine,
    current_claims: Callable[..., Claims],
    workos: WorkOSClient | None,
    webhook_secret: str = "",
    staff_organization_id: str = "",
    require_workos: bool = False,
) -> None:
    """Mount the identity routes. They are always mounted so each has a flag owner; ones whose
    settings are missing answer 503 rather than disappearing."""
    # Annotated, so the dependency isn't a call in an argument default.
    SignedIn = Annotated[Claims, Depends(current_claims)]

    @app.post("/api/onboarding/complete", status_code=201)
    def complete_onboarding(body: OnboardingRequest, claims: SignedIn):
        identity = None
        if workos is not None:
            try:
                identity = workos.get_user(claims.subject)
            except WorkOSNotFound as error:
                raise HTTPException(
                    status_code=401,
                    detail={"code": "token_invalid", "message": "Sign in again to continue."},
                    headers={"WWW-Authenticate": "Bearer"},
                ) from error
            except WorkOSError as error:
                raise _unavailable() from error
            email, verified = identity.email, identity.email_verified
        elif require_workos:
            raise _unavailable("Account setup is temporarily unavailable.")
        else:
            email, verified = claims.email, claims.email_verified
        if not email or verified is not True:
            raise HTTPException(
                status_code=403,
                detail={"code": "verified_email_required", "message": "Verify your email first."},
            )
        if body.age_confirmed is not True:
            raise HTTPException(
                status_code=400,
                detail={"code": "age_confirmation_required", "minimum_age": 13},
            )
        with transaction(engine) as conn:
            if accounts.is_revoked(conn, claims):
                raise refusal(accounts.SessionRevoked("this session was signed out"))
            if (
                emergency_state.load(conn).signups_disabled
                and accounts.user_by_subject(conn, claims.subject) is None
            ):
                # The `signups.disabled` emergency control: existing accounts still finish.
                raise HTTPException(
                    status_code=403,
                    detail={"code": "signups_closed",
                            "message": "New accounts are paused for a short while."},
                )
            try:
                provisioned = accounts.provision(
                    conn, claims, age_confirmed=True, timezone=body.timezone, identity=identity
                )
            except accounts.AccountDeleted as error:
                raise refusal(error) from error
            except accounts.AgeConfirmationRequired as error:
                raise HTTPException(
                    status_code=400, detail={"code": "age_confirmation_required"}
                ) from error
            except ValueError as error:
                raise HTTPException(status_code=400, detail={"code": "invalid_timezone"}) from error
            if provisioned.created:
                # Only a new account starts on Free; repeating onboarding must not undo a plan.
                quota.set_limit(conn, provisioned.workspace.id, plans.plan_for(plans.DEFAULT_PLAN))
        return {
            "user_id": provisioned.user.id,
            "workspace_id": provisioned.workspace.id,
            "plan": "free",
            "created": provisioned.created,
        }

    @app.post("/api/account/sign-out-everywhere")
    def sign_out_everywhere(claims: SignedIn):
        """Revoke every WorkOS session, record their ids and the cut-off. Suspended accounts
        may still do this."""
        principal = principal_or_refusal(engine, claims, allow_suspended=True)
        result = sessions.sign_out_everywhere(
            engine, workos, principal.user.id, actor_id=principal.user.id
        )
        if claims.session_id:
            # This page's own session too, even if WorkOS didn't list it.
            with transaction(engine) as conn:
                sessions.record_revoked(
                    conn,
                    claims.session_id,
                    user_id=principal.user.id,
                    reason=sessions.REASON_SIGN_OUT,
                )
        # What outlives a session: playback leases on every device. Their sign-out events also
        # wake this person's open event streams, which re-check the token and close.
        devices_signed_out, playback_stopped = sessions.sign_out_devices(
            engine, principal.user.id
        )
        answer = {
            "revoked_before": result.revoked_before,
            "sessions_revoked": len(result.revoked),
            "devices_signed_out": devices_signed_out,
            "playback_stopped": playback_stopped > 0,
            "message": "Every device is signed out.",
        }
        if result.complete or (workos is None and not require_workos):
            return answer
        raise HTTPException(
            status_code=502,
            detail={
                "code": "sign_out_incomplete",
                "message": "Signed out here, but some devices may stay signed in. Try again.",
                "sessions_not_revoked": len(result.failed),
                "sessions_listed": result.listed,
            },
        )

    @app.post("/api/account/problem-report", status_code=204)
    def problem_report(body: ProblemReport, claims: SignedIn):
        """A page stopped drawing, or could not load after a deploy: one log line with the
        reference the person was shown, so support can find it, and a count by kind. No page
        content, no error text (it can hold personal data), nothing stored."""
        from selecta.observability import metrics

        principal = principal_or_refusal(engine, claims, allow_suspended=True)
        where = "".join(char for char in body.where if char.isprintable())[:200]
        logger.warning(
            "client.problem %s kind=%s user=%s where=%r build=%r", body.reference, body.kind,
            principal.user.id, where, body.build[:80],
        )
        metrics.add("selecta_client_problems_total", kind=body.kind)

    @app.post("/api/account/verification-email")
    def resend_verification_email(claims: SignedIn):
        """Send the verification email again, from the verify-email gate (Resend email,
        identity.verify_email). One a minute and five an hour per person; the answer says, in
        whole seconds, how long until the next is allowed, so the gate's ring empties over the
        real wait. Signed in is enough: the person has no account until their email is verified."""
        from selecta.identity import verify_email

        if workos is None:
            raise _unavailable(
                "The email can't be sent again from here. Sign out and sign in again for a new one."
            )
        sent, wait = verify_email.take(engine, claims.subject)
        seconds = verify_email.whole_seconds(wait)
        if not sent:
            raise HTTPException(
                status_code=429,
                detail={"code": "verification_email_wait",
                        "message": "An email was sent a moment ago. "
                                   "Wait a little before sending another.",
                        "retry_after_s": seconds},
                headers={"Retry-After": str(seconds)},
            )
        try:
            workos.send_verification_email(claims.subject)
        except WorkOSError as error:
            verify_email.give_back(engine, claims.subject)
            raise _unavailable(
                "The email couldn't be sent just now. Try again in a minute."
            ) from error
        return {"sent": True, "retry_after_s": seconds}

    @app.put("/api/account/workspace-name")
    def rename_workspace(body: WorkspaceNameRequest, request: Request, claims: SignedIn):
        """Rename the personal workspace (it starts as "Personal"). Its owner only; a name is
        one line of plain text, 1 to 60 characters once trimmed."""
        import sqlalchemy as sa

        from selecta.authz.roles import WorkspaceAction
        from selecta.identity.schema import workspaces

        name = " ".join(body.name.split())
        if not name or any(ord(char) < 32 for char in body.name if char not in "	 "):
            raise HTTPException(status_code=400, detail={
                "code": "workspace_name_invalid", "message": "Give the workspace a short name.",
            })
        principal = principal_or_refusal(engine, claims, request.headers.get("x-workspace-id"))
        if not principal.can(WorkspaceAction.MEMBERS_MANAGE):
            raise HTTPException(status_code=403, detail={
                "code": "workspace_rename_not_permitted",
                "message": "Only the workspace owner can rename it.",
            })
        with transaction(engine, principal.workspace.id) as conn:
            conn.execute(
                sa.update(workspaces).where(workspaces.c.id == principal.workspace.id)
                .values(name=name)
            )
        return {"name": name}

    @app.delete("/api/account", status_code=202)
    def delete_account(claims: SignedIn):
        """Hide the account, enqueue its durable deletion workflow, and end its sessions."""
        principal = principal_or_refusal(engine, claims, allow_suspended=True)
        try:
            with transaction(engine) as conn:
                plan = accounts.start_account_deletion(
                    conn,
                    principal.user.id,
                    requested_by=principal.user.id,
                    reason="account holder requested deletion",
                )
        except LastOwner as error:
            raise HTTPException(
                status_code=409, detail={"code": "last_owner", "message": str(error)}
            ) from error
        if workos is not None:
            # Best effort: the deletion marker and cut-off already refuse every token.
            try:
                sessions.sign_out_everywhere(
                    engine,
                    workos,
                    principal.user.id,
                    reason=sessions.REASON_ACCOUNT_DELETION,
                    actor_id=principal.user.id,
                )
            except Exception as problem:  # noqa: BLE001 - deletion succeeded; logged below
                logger.warning(
                    "WorkOS sessions not revoked on deletion (%s)", type(problem).__name__
                )
        return {
            "status": "deletion_queued",
            "erase_after": plan.erase_after,
            "backups_clear_by": plan.backups_clear_by,
        }

    @app.post("/api/webhooks/workos")
    async def workos_webhook(request: Request):
        """Verify, store once, and act on a WorkOS event (§7A.4)."""
        if not webhook_secret:
            raise HTTPException(status_code=503, detail={"code": "webhook_unconfigured"})
        # Unauthenticated until the signature is checked, so never buffer more than the limit
        # (SEC-AF-1): refuse a declared oversize body up front and stop reading past the limit.
        declared = request.headers.get("content-length")
        if declared and (not declared.isdigit() or int(declared) > MAX_WEBHOOK_BYTES):
            raise HTTPException(status_code=413, detail={"code": "webhook_too_large"})
        buffer = bytearray()
        async for chunk in request.stream():
            buffer.extend(chunk)
            if len(buffer) > MAX_WEBHOOK_BYTES:
                raise HTTPException(status_code=413, detail={"code": "webhook_too_large"})
        raw = bytes(buffer)
        try:
            signed = workos_signature.verify_signature(
                raw, request.headers.get(workos_signature.HEADER), webhook_secret
            )
            event = workos_events.parse(raw)
        except workos_signature.SignatureError as error:
            raise HTTPException(status_code=400, detail={"code": error.reason}) from error
        except workos_events.MalformedEvent as error:
            raise HTTPException(status_code=400, detail={"code": "invalid_event"}) from error
        if workos is None:
            raise _unavailable("WorkOS isn't configured, so events can't be checked.")

        def fresh(now: float) -> None:
            workos_signature.check_freshness(signed, now)

        try:
            outcome = await run_in_threadpool(
                workos_events.deliver, engine, workos, event, fresh=fresh
            )
        except workos_signature.SignatureError as error:
            raise HTTPException(status_code=400, detail={"code": error.reason}) from error
        if outcome.retry:
            raise HTTPException(
                status_code=503, detail={"code": "retry_later", "status": outcome.status}
            )
        return {"status": outcome.status, "duplicate": outcome.status == "duplicate"}

    @app.post("/api/admin/session", status_code=201)
    def start_admin_session(claims: SignedIn):
        """Enter the admin console: a fresh staff-organization token becomes a privileged
        session of at most an hour (§7A.5)."""
        refused: privileged.PrivilegedSessionRefused | None = None
        with transaction(engine) as conn:
            try:
                session = privileged.start(
                    conn, claims, staff_organization_id=staff_organization_id
                )
            except privileged.PrivilegedSessionRefused as error:
                refused = error  # leave the block normally so the refusal's audit commits
            except accounts.IdentityError as error:
                raise refusal(error) from error
        if refused is not None:
            status = {"staff_console_unconfigured": 503, "fresh_sign_in_required": 401}.get(
                refused.code, 403
            )
            raise HTTPException(
                status_code=status, detail={"code": refused.code, "message": str(refused)}
            )
        return {
            "id": session.id,
            "issued_at": session.issued_at,
            "mfa_at": session.mfa_at,
            "expires_at": session.expires_at,
        }


__all__ = [
    "REQUEST_METHOD",
    "SAFE_METHODS",
    "OnboardingRequest",
    "install_routes",
    "principal_or_refusal",
    "refusal",
    "request_method",
]
