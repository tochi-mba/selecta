"""One account's own limits, set by staff on the customer page (doc 07b, T-20261124-22ca).

A plan sets every account's storage and daily or monthly allowances. Staff can give one account
its own number for one of them (a pilot with more storage, a customer whose analyses ran out on
launch day) with a reason; the plan's number is used again once the limit is cleared. Lucy's
allowance is set per account already (`ai.usage_allowance`, the factor on the same page), so it
is not repeated here.

How it applies, behind `admin.account_limits` (off: every account has its plan's numbers, and
the rows stay):

- allowances: `usage.allowances.try_consume` and `remaining` ask `effective_limit` for the
  account's own number before they count, so every caller (hosted analysis, transitions,
  speculative work, exports) and every meter agrees;
- storage: `billing.offers.storage_limit` returns the account's own number, and setting or
  clearing it applies the limit at once (`offers.apply_storage_limit`). Lowering it below what is
  stored makes uploads read-only, as quotas always do; nothing is deleted.

A row is ended, never deleted, so the history is kept; the newest live row of a kind wins. Each
change is Careful (`account.limit`): a reason, a version check against what the console showed,
never the actor's own account, and an audit row `admin.account.limit`.
"""

from __future__ import annotations

from typing import Any

import sqlalchemy as sa
from sqlalchemy.engine import Connection

from selecta.admin import safety
from selecta.admin.commands import _account_resource, _not_own_account
from selecta.admin.settings_schema import account_limits
from selecta.authz.check import Actor
from selecta.persistence import db_now, new_id

FLAG = "admin.account_limits"
PERMISSION = "accounts.configure"
STORAGE = "storage_bytes"
# What staff can set for one account: the kind, how the console names it, its unit, and the most
# it may be (a typo of three extra zeros is refused rather than granted).
KINDS: dict[str, dict[str, Any]] = {
    STORAGE: {"label": "Cloud library storage", "unit": "bytes", "most": 10 * 1024**4},
    "analysis_song": {"label": "Song analyses a day", "unit": "songs", "most": 100_000},
    "transition_cpu_seconds": {"label": "Transition rendering a day", "unit": "seconds",
                               "most": 7 * 86_400},
    "speculative_cpu_seconds": {"label": "Work done ahead a day", "unit": "seconds",
                                "most": 7 * 86_400},
    "export": {"label": "Mix files a month", "unit": "files", "most": 10_000},
}


def enabled() -> bool:
    from selecta import flags

    return flags.on_if_known(FLAG)


def _live(conn: Connection, workspace_id: str, kind: str | None = None):
    query = sa.select(account_limits).where(
        account_limits.c.workspace_id == workspace_id, account_limits.c.ended_at.is_(None))
    if kind is not None:
        query = query.where(account_limits.c.kind == kind)
    return query.order_by(account_limits.c.created_at.desc(), account_limits.c.id)


def own_limit(conn: Connection, workspace_id: str, kind: str) -> float | None:
    """The account's own number for `kind`, or None when it has none (or the flag is off)."""
    if kind not in KINDS or not enabled():
        return None
    row = conn.execute(_live(conn, workspace_id, kind).limit(1)).mappings().first()
    return float(row["value"]) if row else None


def effective_limit(conn: Connection, workspace_id: str, kind: str,
                    plan_limit: float | None) -> float | None:
    """What an allowance counts against: the account's own number, else the plan's."""
    own = own_limit(conn, workspace_id, kind)
    return plan_limit if own is None else own


def _plan(conn: Connection, workspace_id: str):
    from selecta.billing import plans, stripe_sync

    entitlement = stripe_sync.effective_entitlement(conn, workspace_id)
    try:
        return plans.plan_for(entitlement.plan_id, entitlement.plan_version)
    except plans.UnknownPlan:
        return plans.plan_for(None)


def _plan_value(conn: Connection, workspace_id: str, plan, kind: str) -> float | None:
    if kind == STORAGE:
        from selecta.billing import offers

        return float(offers.plan_storage_limit(conn, workspace_id, plan))
    from selecta.usage import allowances

    value = allowances.limit_for(plan, kind)
    return None if value is None else float(value)


def _row_json(row) -> dict[str, Any]:
    return {"id": row["id"], "kind": row["kind"], "value": float(row["value"]),
            "reason": row["reason"], "actor": row["actor"], "created_at": float(row["created_at"]),
            "ended_at": float(row["ended_at"]) if row["ended_at"] is not None else None,
            "ended_by": row["ended_by"]}


def version(conn: Connection, workspace_id: str, kind: str) -> str:
    row = conn.execute(_live(conn, workspace_id, kind).limit(1)).mappings().first()
    return safety.version_of(kind, row["id"] if row else None)


def limits(conn: Connection, actor: Actor, user_id: str) -> dict[str, Any]:
    """Each limit staff can set for this account: the plan's number, the account's own if it
    has one, what applies now, and the last changes."""
    resource = _account_resource(conn, actor, user_id, "accounts.read_metadata")
    workspace_id = resource.workspace_id
    if workspace_id is None:
        raise LookupError("This account has no personal workspace.")
    plan = _plan(conn, workspace_id)
    history = [_row_json(row) for row in conn.execute(
        sa.select(account_limits).where(account_limits.c.workspace_id == workspace_id)
        .order_by(account_limits.c.created_at.desc()).limit(50)).mappings()]
    on = enabled()
    out = []
    for kind, about in KINDS.items():
        plan_value = _plan_value(conn, workspace_id, plan, kind)
        own = next((row for row in history if row["kind"] == kind and row["ended_at"] is None),
                   None)
        out.append({"kind": kind, **about, "plan": plan_value,
                    "own": own, "applies": own["value"] if own and on else plan_value,
                    "version": version(conn, workspace_id, kind)})
    return {"workspace_id": workspace_id, "plan": plan.id, "enabled": on, "limits": out,
            "history": history}


def _after(conn: Connection, workspace_id: str, kind: str) -> None:
    if kind == STORAGE:
        from selecta.billing import offers

        offers.apply_storage_limit(conn, workspace_id)


def set_limit(conn: Connection, actor: Actor, user_id: str, kind: str, *,
              value: float | str | None, reason: str, intent: safety.Intent) -> dict[str, Any]:
    """Give the account its own number for `kind`, or clear it (`value` None) so the plan's
    number applies again. The permission is checked before anything else is looked at."""
    resource = _account_resource(conn, actor, user_id, PERMISSION)
    if kind not in KINDS:
        raise ValueError(f"A limit is one of {', '.join(KINDS)}.")
    if not reason.strip():
        raise ValueError("Every admin command needs a reason.")
    try:
        value = None if value is None else float(value)
    except ValueError:
        raise ValueError(f"{KINDS[kind]['label']} is a number.") from None
    if value is not None and not (0 <= value <= KINDS[kind]["most"]):
        raise ValueError(f"{KINDS[kind]['label']} is between 0 and {KINDS[kind]['most']:,}.")
    workspace_id = resource.workspace_id
    if workspace_id is None:
        raise LookupError("This account has no personal workspace.")
    _not_own_account(conn, actor, user_id, PERMISSION, workspace_id)
    safety.guard(conn, actor, "account.limit", intent,
                 current_version=version(conn, workspace_id, kind))
    now = db_now(conn)
    before = own_limit(conn, workspace_id, kind) if enabled() else None
    conn.execute(sa.update(account_limits).where(
        account_limits.c.workspace_id == workspace_id, account_limits.c.kind == kind,
        account_limits.c.ended_at.is_(None)).values(ended_at=now, ended_by=actor.user_id))
    if value is not None:
        conn.execute(account_limits.insert().values(
            workspace_id=workspace_id, id=new_id(), kind=kind, value=float(value),
            reason=reason.strip(), actor=actor.user_id, created_at=now))
    _after(conn, workspace_id, kind)
    safety.record(conn, actor, "account.limit", resource_type="user", resource_id=user_id,
                  workspace_id=workspace_id, reason=reason.strip(), kind=kind, value=value,
                  before=before)
    return limits(conn, actor, user_id)


__all__ = ["FLAG", "KINDS", "STORAGE", "effective_limit", "enabled", "limits", "own_limit",
           "set_limit"]
