"""Saved segments and bulk configuration from the console (doc 07b, T-20261124-c58a).

A segment is a saved list of accounts (emails or workspace ids, kept as workspace ids only) or a
saved filter (plan, joined between two dates, has a cloud library). It is resolved each time it
is used, so a filter follows the accounts as they change; a list stays the accounts it named.

Bulk configuration switches one feature on, off or back to everyone's for every account in a
segment, the per-account switch of the customer page (`admin.account_config`) for many at once:

1. a dry run (`configure_dry_run`): the count, a sample with each account's value now, and the
   digest the real run must quote; nothing changes;
2. the run (`propose_configure`): the dry run's digest as the version and the count typed back,
   then a delayed action (`accounts.bulk_configure`) that waits 15 minutes, alerts every Owner
   and can be cancelled. The accounts are fixed when it is proposed;
3. the executor (`execute_configure`) writes one new flag rules version with every account in
   the managed on or off rule, so the Flags page history can roll the whole change back.

At most 500 accounts a run (`BULK_MAX`). Saving and archiving a segment and every run are in the
audit log. Behind `admin.segments` (off: the section and its routes are gone; segments stay).
"""

from __future__ import annotations

from typing import Any

import sqlalchemy as sa
from sqlalchemy.engine import Connection

from selecta import flags
from selecta.admin import safety
from selecta.admin.account_config import HOSTED, VALUES, _with, account_value
from selecta.admin.settings_schema import staff_segments
from selecta.authz import audit, delayed
from selecta.authz.check import Actor, authorize, ensure_not_own_workspace
from selecta.authz.scopes import ResourceRef
from selecta.flags import rules as flag_rules
from selecta.identity.schema import users, workspaces
from selecta.persistence import db_now, new_id
from selecta.usage.schema import quota_state

BULK_MAX = 500
FILTER_KEYS = ("plan", "created_after", "created_before", "hosted")
SEGMENTS = ResourceRef("staff_segments", None)


def _personal():
    return sa.select(workspaces.c.id).select_from(
        workspaces.join(users, users.c.id == workspaces.c.owner_user_id)
    ).where(workspaces.c.kind == "personal", users.c.deleted_at.is_(None))


def _clean(conn: Connection, definition: dict[str, Any]) -> dict[str, Any]:
    """A segment as it is kept: a list resolved to workspace ids, or a filter's known terms."""
    kind = definition.get("kind")
    if kind == "list":
        names = [str(item).strip() for item in definition.get("accounts") or [] if
                 str(item).strip()]
        if not names:
            raise ValueError("A list names at least one account.")
        if len(names) > BULK_MAX:
            raise ValueError(f"A list names at most {BULK_MAX} accounts.")
        emails = [name.lower() for name in names if "@" in name]
        ids = [name for name in names if "@" not in name]
        found = set(conn.execute(_personal().where(workspaces.c.id.in_(ids))).scalars()) if ids \
            else set()
        if emails:
            found |= set(conn.execute(_personal().where(
                sa.func.lower(users.c.email).in_(emails))).scalars())
        missing = len(names) - len(found)
        return {"kind": "list", "workspace_ids": sorted(found), "unmatched": max(0, missing)}
    if kind == "filter":
        out: dict[str, Any] = {"kind": "filter"}
        plan = definition.get("plan")
        if plan:
            from selecta.billing import plans

            if plan not in plans.PLAN_IDS:
                raise ValueError(f"A plan is one of {', '.join(plans.PLAN_IDS)}.")
            out["plan"] = plan
        for key in ("created_after", "created_before"):
            if definition.get(key) is not None:
                out[key] = float(definition[key])
        if definition.get("hosted") is not None:
            out["hosted"] = bool(definition["hosted"])
        if len(out) == 1:
            raise ValueError("A filter needs at least one term: plan, joined dates or cloud "
                             "library.")
        return out
    raise ValueError("A segment is a list or a filter.")


def resolve(conn: Connection, definition: dict[str, Any], limit: int = BULK_MAX + 1) -> list[str]:
    """The segment's workspace ids now, at most `limit` (one over the cap says "too many")."""
    if definition.get("kind") == "list":
        ids = list(definition.get("workspace_ids") or [])
        live = set(conn.execute(_personal().where(workspaces.c.id.in_(ids))).scalars()) if ids \
            else set()
        return sorted(live)[:limit]
    query = _personal().join(quota_state, quota_state.c.workspace_id == workspaces.c.id,
                             isouter=True)
    if "plan" in definition:
        plan = definition["plan"]
        query = query.where(sa.func.coalesce(quota_state.c.plan_id, "free") == plan)
    if "created_after" in definition:
        query = query.where(users.c.created_at >= definition["created_after"])
    if "created_before" in definition:
        query = query.where(users.c.created_at < definition["created_before"])
    if "hosted" in definition:
        from selecta.admin.account_config import workspaces_with_hosted

        hosted = workspaces_with_hosted(conn)
        query = query.where(workspaces.c.id.in_(hosted) if definition["hosted"]
                            else workspaces.c.id.not_in(hosted))
    return list(conn.execute(query.order_by(workspaces.c.id).limit(limit)).scalars())


def _row(conn: Connection, segment_id: str):
    row = conn.execute(sa.select(staff_segments).where(
        staff_segments.c.id == segment_id, staff_segments.c.archived_at.is_(None))
    ).mappings().first()
    if row is None:
        raise LookupError(f"There's no segment {segment_id!r}.")
    return row


def _json(conn: Connection, row) -> dict[str, Any]:
    found = resolve(conn, row["definition"])
    return {"id": row["id"], "name": row["name"], "definition": row["definition"],
            "actor": row["actor"], "created_at": float(row["created_at"]),
            "count": min(len(found), BULK_MAX), "too_many": len(found) > BULK_MAX}


def list_segments(conn: Connection, actor: Actor) -> dict[str, Any]:
    authorize(conn, actor, "accounts.list", SEGMENTS)
    rows = conn.execute(sa.select(staff_segments).where(staff_segments.c.archived_at.is_(None))
                        .order_by(staff_segments.c.created_at.desc()).limit(100)).mappings()
    return {"segments": [_json(conn, row) for row in rows], "max": BULK_MAX}


def save(conn: Connection, actor: Actor, *, name: str, definition: dict[str, Any]) -> dict:
    authorize(conn, actor, "accounts.list", SEGMENTS)
    name = " ".join(name.split())
    if not name or len(name) > 120:
        raise ValueError("A segment has a name of at most 120 characters.")
    kept = _clean(conn, definition)
    segment_id = new_id()
    conn.execute(staff_segments.insert().values(id=segment_id, name=name, definition=kept,
                                                actor=actor.user_id, created_at=db_now(conn)))
    audit.record(conn, actor_id=actor.user_id, action="admin.segment.save",
                 result=audit.AuditResult.SUCCESS, resource_type="staff_segments",
                 resource_id=segment_id, request_id=actor.request_id,
                 metadata={"kind": kept["kind"], "count": len(resolve(conn, kept))})
    return _json(conn, _row(conn, segment_id))


def archive(conn: Connection, actor: Actor, segment_id: str) -> dict[str, Any]:
    authorize(conn, actor, "accounts.list", SEGMENTS)
    _row(conn, segment_id)
    conn.execute(sa.update(staff_segments).where(staff_segments.c.id == segment_id)
                 .values(archived_at=db_now(conn)))
    audit.record(conn, actor_id=actor.user_id, action="admin.segment.archive",
                 result=audit.AuditResult.SUCCESS, resource_type="staff_segments",
                 resource_id=segment_id, request_id=actor.request_id)
    return {"archived": segment_id}


def _permission(flag_id: str) -> str:
    return "accounts.configure" if flag_id == HOSTED else "flags.user_override"


def _check_switch(flag_id: str, value: str) -> None:
    if value not in VALUES:
        raise ValueError(f"A switch is one of {', '.join(VALUES)}.")
    if flag_id not in flags.registry() or flag_rules.is_untargetable(flag_id):
        raise ValueError(f"{flag_id!r} can't be switched for one account.")


def digest(ids: list[str], flag_id: str, value: str) -> str:
    return safety.version_of(sorted(ids), flag_id, value)


def configure_dry_run(conn: Connection, actor: Actor, segment_id: str, *, flag_id: str,
                      value: str) -> dict[str, Any]:
    """What switching `flag_id` to `value` for the segment would do, changing nothing."""
    _check_switch(flag_id, value)
    authorize(conn, actor, _permission(flag_id), SEGMENTS)
    row = _row(conn, segment_id)
    ids = resolve(conn, row["definition"])
    rules = flag_rules.current_rules(conn, flag_id)
    changing = [i for i in ids[:BULK_MAX] if account_value(rules, i) != value]
    return {"segment_id": segment_id, "flag_id": flag_id, "value": value,
            "count": min(len(ids), BULK_MAX), "changing": len(changing), "max": BULK_MAX,
            "too_many": len(ids) > BULK_MAX,
            "sample": [{"workspace_id": i, "value_now": account_value(rules, i)}
                       for i in ids[:5]],
            "digest": digest(ids[:BULK_MAX], flag_id, value)}


def propose_configure(conn: Connection, actor: Actor, segment_id: str, *, flag_id: str,
                      value: str, reason: str, intent: safety.Intent) -> delayed.DangerousAction:
    """Queue the switch for every account in the segment (15 minutes, cancellable)."""
    reason = reason.strip()
    if not reason:
        raise ValueError("Every admin command needs a reason.")
    found = configure_dry_run(conn, actor, segment_id, flag_id=flag_id, value=value)
    if found["too_many"]:
        raise ValueError(f"A run switches at most {BULK_MAX} accounts; narrow the segment.")
    if not found["count"]:
        raise ValueError("The segment has no accounts now; nothing to switch.")
    if intent.version is None:
        from selecta.admin.http import CommandRefused

        raise CommandRefused(409, "dry_run_required", "Run the dry run first.")
    ids = resolve(conn, _row(conn, segment_id)["definition"])[:BULK_MAX]
    ensure_not_own_workspace(conn, actor, _permission(flag_id), ids)
    safety.guard(conn, actor, "segment.configure", intent, current_version=found["digest"],
                 target=str(found["count"]))
    action = delayed.propose(conn, actor, delayed.ActionKind.ACCOUNTS_BULK_CONFIGURE,
                             {"segment_id": segment_id, "flag_id": flag_id, "value": value,
                              "workspace_ids": ids},
                             reason=reason, resource=SEGMENTS)
    safety.record(conn, actor, "segment.configure", resource_type="staff_segments",
                  resource_id=segment_id, workspace_id=None, reason=reason, flag_id=flag_id,
                  value=value, count=len(ids), delayed_action=action.id)
    return action


def execute_configure(conn: Connection, action: delayed.DangerousAction) -> dict[str, Any]:
    """The executor: one new rules version with every named account switched."""
    if action.kind is not delayed.ActionKind.ACCOUNTS_BULK_CONFIGURE:
        raise ValueError(f"not a bulk configuration: {action.kind}")
    payload = action.payload
    flag_id, value = payload["flag_id"], payload["value"]
    _check_switch(flag_id, value)
    rules = flag_rules.current_rules(conn, flag_id)
    for workspace_id in payload["workspace_ids"]:
        rules = _with(rules, workspace_id, value)
    saved = flag_rules.save(conn, flag_id, rules, author=action.proposer_id,
                            reason=f"{flag_id} {value} for a segment of "
                                   f"{len(payload['workspace_ids'])}: {action.reason}")
    audit.record(conn, actor_id=action.proposer_id, action="admin.segment.configured",
                 result=audit.AuditResult.SUCCESS, resource_type="staff_segments",
                 resource_id=payload["segment_id"], reason=action.reason, approval_id=action.id,
                 metadata={"flag_id": flag_id, "value": value,
                           "count": len(payload["workspace_ids"]), "version": saved.version})
    return {"switched": len(payload["workspace_ids"]), "flag_version": saved.version}


__all__ = ["BULK_MAX", "archive", "configure_dry_run", "execute_configure", "list_segments",
           "propose_configure", "resolve", "save"]
