"""What the customer should be told about their subscription right now (docs/saas/08-billing.md).

`stripe_sync` decides what a workspace may use; this module turns the same records into the one
billing moment the person needs to hear about, so a failed renewal is never invisible:

| state | when | the date given |
|---|---|---|
| `payment_failed` | a renewal failed and the 7 days of grace are running | when the grace ends |
| `action_required` | the bank wants a payment confirmed (3D Secure) | when the plan ends |
| `cancelling` | the plan was cancelled and runs to the end of its period | when it ends |
| `ended_payment_failed` | the plan dropped to Free because payment failed | when it ended |
| `pausing` | a pause chosen in the portal, not started (`billing.pause`) | when it pauses |
| `paused` | the plan is paused (flag `billing.pause`): Free until it restarts | when it paused |

`pausing` also carries `resumes_at`, when Stripe starts the plan again (None when no date is set).
Anything else (a healthy plan, Free from the start, a plain cancellation that has run out) says
nothing. `key` changes whenever the state or its date changes, so a notice the person dismissed
comes back for a new event and never for the same one.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from typing import Any

import sqlalchemy as sa
from sqlalchemy.engine import Connection

from selecta.billing import plans
from selecta.billing.schema import entitlement_snapshots, stripe_events, subscriptions
from selecta.billing.stripe_sync import PAST_DUE_GRACE_SECONDS, Entitlement

# How long after a plan ended for a failed payment the notice is still offered.
ENDED_NOTICE_SECONDS = 30 * 86_400
PAUSE_FLAG = "billing.pause"
# Invoice events that settle whether a payment still waits on the person.
_INVOICE_EVENTS = ("invoice.payment_action_required", "invoice.paid", "invoice.payment_failed")
_PAYMENT_ENDED = frozenset({"past_due_expired", "unpaid"})


def _opaque(event: str) -> str:
    """A key that names one billing event without saying what it was or when."""
    return hashlib.sha256(event.encode()).hexdigest()[:24]


def plan_label(plan_id: str | None, version: int | None = None) -> str:
    return plans.plan_for(plan_id, version).label


def _latest_subscription(conn: Connection, workspace_id: str) -> Mapping[str, Any] | None:
    return conn.execute(
        sa.select(subscriptions)
        .where(subscriptions.c.workspace_id == workspace_id)
        .order_by(subscriptions.c.updated_at.desc())
        .limit(1)
    ).mappings().first()


def _last_paid_snapshot(conn: Connection, workspace_id: str) -> Mapping[str, Any] | None:
    return conn.execute(
        sa.select(entitlement_snapshots)
        .where(entitlement_snapshots.c.workspace_id == workspace_id,
               entitlement_snapshots.c.plan_id != "free")
        .order_by(entitlement_snapshots.c.version.desc())
        .limit(1)
    ).mappings().first()


def action_required(conn: Connection, subscription_id: str | None) -> bool:
    """Whether the newest invoice event for this subscription asks the person to confirm."""
    if not subscription_id:
        return False
    kind = conn.execute(
        sa.select(stripe_events.c.type)
        .where(stripe_events.c.type.in_(_INVOICE_EVENTS),
               stripe_events.c.refs["subscription"].as_string() == subscription_id)
        .order_by(stripe_events.c.stripe_created.desc(), stripe_events.c.received_at.desc())
        .limit(1)
    ).scalar()
    return kind == "invoice.payment_action_required"


def _cancelled_for_payment(raw: Mapping[str, Any]) -> bool:
    details = raw.get("cancellation_details") or {}
    return details.get("reason") == "payment_failed"


def pause_on() -> bool:
    """Whether a paused plan is said at all: the `billing.pause` flag, as this request or this
    process reads it. Off, a paused plan says nothing, as before there was a pause."""
    from selecta import flags

    return flags.on_if_known(PAUSE_FLAG)


def _stamp(value: Any) -> float | None:
    """Unix seconds from a schedule date, given as a number or as `{"timestamp": ...}`."""
    if isinstance(value, Mapping):
        value = value.get("timestamp")
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def upcoming_pause(raw: Mapping[str, Any], now: float) -> tuple[float, float | None] | None:
    """A pause chosen in the portal that has not started: when it starts and, when one is set,
    when Stripe starts the plan again (T-20261129-3f80).

    The portal keeps both on the subscription schedule it creates, not on the subscription:
    `schedule.pause_schedules[].pause.pause_at` and `.resume.resume_at` in Unix seconds, each
    with `status.type` "scheduled" until it happens (Stripe's "Pause and resume subscriptions"
    guide, API 2026-09-30.endive). The subscription is read with `expand[]=schedule`
    (`webhooks.HttpStripeClient`), so the schedule is stored with it. None when there is no
    schedule, it was not expanded, or the pause has started, failed or passed."""
    schedule = raw.get("schedule")
    if not isinstance(schedule, Mapping):
        return None
    for entry in schedule.get("pause_schedules") or []:
        if not isinstance(entry, Mapping):
            continue
        pause = entry.get("pause") or {}
        at = _stamp(pause.get("pause_at"))
        if (pause.get("status") or {}).get("type") != "scheduled" or at is None or at <= now:
            continue
        resume = entry.get("resume") or {}
        back = _stamp(resume.get("resume_at"))
        waiting = (resume.get("status") or {}).get("type") == "scheduled"
        return at, back if waiting and back is not None and back > at else None
    return None


def paused_since(raw: Mapping[str, Any]) -> float | None:
    """When Stripe says the subscription became paused (`status_details.paused`), if it says."""
    details = (raw.get("status_details") or {}).get("paused") or {}
    when = details.get("transitioned_at") if isinstance(details, Mapping) else None
    return float(when) if when else None


def describe(
    conn: Connection, workspace_id: str, entitlement: Entitlement, now: float
) -> dict[str, Any] | None:
    """The billing moment for the account payload, or None when there is nothing to say."""
    if entitlement.source == "override":
        return None  # staff decided the plan; Stripe's state is not the person's to act on
    sub = _latest_subscription(conn, workspace_id)
    raw = dict(sub["raw"] or {}) if sub else {}
    sub_id = sub["stripe_subscription_id"] if sub else None
    reason = entitlement.reason

    def said(state: str, plan_label: str, at: float | None, **more: Any) -> dict[str, Any]:
        when = round(float(at)) if at else None
        return {"state": state, "plan_label": plan_label, "at": when,
                "key": _opaque(f"{state}:{sub_id or workspace_id}:{when or 0}"), **more}

    paid_label = plan_label(entitlement.plan_id, entitlement.plan_version)
    if entitlement.plan_id != "free":
        if reason == "past_due_grace" and action_required(conn, sub_id):
            return said("action_required", paid_label, entitlement.valid_until)
        if reason == "past_due_grace":
            return said("payment_failed", paid_label, entitlement.valid_until)
        if reason in ("cancel_at_period_end", "cancel_at"):
            return said("cancelling", paid_label, entitlement.valid_until)
        coming = upcoming_pause(raw, now) if pause_on() else None
        if coming is not None:
            back = round(coming[1]) if coming[1] else None
            return said("pausing", paid_label, coming[0], resumes_at=back)
        return None
    # On Free: the first payment waiting on the bank, or a plan that ended for want of payment.
    if sub is not None and sub["status"] == "incomplete":
        return said("action_required", plan_label(_price_plan(sub)), None)
    last = _last_paid_snapshot(conn, workspace_id)
    if sub is not None and sub["status"] == "paused":
        # Paused, so on Free until Stripe starts it again; named by the plan that is paused.
        plan_id = _price_plan(sub)
        if plan_id is None and last is None:
            return None
        label = (plan_label(plan_id) if plan_id
                 else plan_label(last["plan_id"], last["plan_version"]))
        return said("paused", label, paused_since(raw)) if pause_on() else None
    if last is None:
        return None
    ended_at: float | None = None
    if reason in _PAYMENT_ENDED or (reason == "lapsed" and last["reason"] == "past_due_grace"):
        since = sub["past_due_since"] if sub else None
        ended_at = (since + PAST_DUE_GRACE_SECONDS) if since else last["valid_until"]
    elif reason == "canceled" and _cancelled_for_payment(raw):
        ended_at = raw.get("ended_at") or raw.get("canceled_at")
    if ended_at is None:
        return None
    if now - float(ended_at) > ENDED_NOTICE_SECONDS:
        return None
    return said("ended_payment_failed", plan_label(last["plan_id"], last["plan_version"]), ended_at)


def for_account(
    conn: Connection, principal: Any, entitlement: Entitlement, now: float
) -> dict[str, Any] | None:
    """`describe`, plus whether this person may fix it (only billing managers open the portal)."""
    from selecta.authz.roles import WorkspaceAction

    found = describe(conn, principal.workspace.id, entitlement, now)
    if found is not None:
        found["can_manage"] = bool(principal.can(WorkspaceAction.BILLING_MANAGE))
    return found


def _price_plan(sub: Mapping[str, Any]) -> str | None:
    """The plan a not-yet-paid subscription is for, from the price map; Free when unknown."""
    from selecta.billing.stripe_sync import load_price_map

    try:
        price = load_price_map().get(sub["price_id"] or "")
    except ValueError:
        price = None
    return price.plan_id if price else None


__all__ = ["describe", "for_account", "action_required", "pause_on", "paused_since",
           "upcoming_pause", "ENDED_NOTICE_SECONDS", "PAUSE_FLAG"]
