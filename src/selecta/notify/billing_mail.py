"""The personal plan's billing emails, and which are due (docs/saas/08-billing.md §8.6).

Stripe sends receipts, invoices, the link to confirm a payment the bank asks about (3D Secure),
refund notices and the reminder before a renewal. SelectaDJ sends the five below, because only
SelectaDJ knows what each means for the account (the grace date, what Free keeps). The Stripe
dashboard must have its own "failed payment" email turned off so nobody gets two for one event
(§8.6 says which switch).

| kind | when | key, with the workspace (sent once) |
|---|---|---|
| `billing_payment_failed` | a renewal failed and 7 days of grace started | grace end |
| `billing_plan_ending` | a cancelled plan ends in 3 days or fewer | end date |
| `billing_plan_ended` | the plan dropped to Free (payment failed or cancelled) | snapshot |
| `billing_plan_paused` | the plan was paused: Free until it restarts (`billing.pause`) | snapshot |
| `billing_plan_now` | the plan became a paid plan, or changed to another | snapshot |

Each is looked for over the last `LOOKBACK_S` (shorter than the outbox's seven days, which is
how `send_once` remembers a key). Only with `billing.standing` on. Dates are in the owner's own
time zone. No amounts: those are Stripe's receipt, which carries VAT correctly.

The plan ended and plan paused emails say nothing has been deleted, which is true on the day. One
thing does go later: mix files the cloud studio made and kept (`artifacts` of kind `export`) are
removed once Free's export retention has run from the day of the drop (`storage.export_expiry`,
`shortened_at`). So an account that has any is told how many, the day they go and to download any
it wants (`SavedExports`). Accounts whose music is on their devices have none and get no such
line; with `cloud.export_expiry` off nothing is removed, so nothing is said (T-20261129-b076).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import sqlalchemy as sa
from sqlalchemy.engine import Connection

from selecta.billing import plans, standing
from selecta.billing.schema import entitlement_snapshots
from selecta.billing.stripe_sync import RENEWAL_SLACK_SECONDS
from selecta.identity.schema import users, workspaces
from selecta.notify import templates
from selecta.notify.mail import SENDER_NAME, Message, valid_address

LOOKBACK_S = 6 * 86_400.0
ENDING_NOTICE_S = 3 * 86_400.0
FLAG = "billing.standing"
_CANCELLING = frozenset({"cancel_at_period_end", "cancel_at"})


@dataclass(frozen=True)
class SavedExports:
    """The mix files an account keeps that Free's retention will remove: how many, when the
    first and the last go, and how many days Free keeps them."""

    count: int
    first: float
    last: float
    days: int


def _exports_words(saved: SavedExports, timezone: str | None) -> str:
    many = saved.count != 1
    files = f"{saved.count} mix file{'s' if many else ''} you made in the cloud studio"
    first, last = day_in(saved.first, timezone), day_in(saved.last, timezone)
    when = f"on {first}" if first == last else f"from {first} to {last}"
    return (f"Free keeps mix files for {saved.days} days, so the {files} will be removed "
            f"{when}. Download any you want to keep from your Library before then.")


def saved_exports(conn: Connection, workspace_id: str) -> SavedExports | None:
    """The account's kept exports and when the first will be removed, or None when it has none
    or none will be removed (`cloud.export_expiry` off, or the plan is unknown)."""
    from selecta import flags
    from selecta.storage import export_expiry
    from selecta.work.schema import artifacts

    if not flags.on_if_known(export_expiry.FLAG):
        return None
    made = conn.execute(
        sa.select(sa.func.count(), sa.func.min(artifacts.c.created_at),
                  sa.func.max(artifacts.c.created_at)).where(
            artifacts.c.workspace_id == workspace_id, artifacts.c.kind == export_expiry.EXPORT_KIND)
    ).one()
    if not made[0]:
        return None
    kept = export_expiry.retention_days(conn, workspace_id)
    if kept is None:
        return None
    since = export_expiry.shortened_at(conn, workspace_id, kept[1]) or 0.0
    def removed(made_at: float) -> float:
        return max(float(made_at), float(since)) + kept[1] * export_expiry.DAY_S

    return SavedExports(int(made[0]), removed(made[1]), removed(made[2]), kept[1])


def day_in(epoch_s: float, timezone: str | None) -> str:
    """"4 December 2026" in the person's own time zone (UTC when it is unknown)."""
    try:
        zone = ZoneInfo(timezone or "UTC")
    except (ZoneInfoNotFoundError, ValueError):
        zone = ZoneInfo("UTC")
    moment = datetime.fromtimestamp(float(epoch_s), UTC).astimezone(zone)
    return f"{moment.day} {moment:%B %Y}"


def _billing_link(site_url: str) -> str:
    return templates._link(site_url, "/account/billing")


def payment_failed(*, to: str, key: str, plan: str, until: float, timezone: str | None,
                   site_url: str = "") -> Message:
    day = day_in(until, timezone)
    return templates._message(
        to=to, kind="billing_payment_failed", key=key,
        subject=f"We couldn't take your {SENDER_NAME} payment",
        lines=[
            f"We couldn't take your last payment for {SENDER_NAME} {plan}.",
            f"Your {plan} plan stays until {day}. Update your card before then to keep it. "
            "Stripe will try the payment again in the meantime.",
            "Your music and mixes are safe whatever happens.",
        ],
        action=("Update your card", _billing_link(site_url)),
    )


def plan_ending(*, to: str, key: str, plan: str, ends: float, timezone: str | None,
                site_url: str = "") -> Message:
    day = day_in(ends, timezone)
    return templates._message(
        to=to, kind="billing_plan_ending", key=key,
        subject=f"Your {SENDER_NAME} {plan} plan ends on {day}",
        lines=[
            f"Your {plan} plan ends on {day}, as you asked. After that you're on Free.",
            "Nothing is deleted. If you change your mind, you can keep your plan from "
            "Plan & billing before then.",
        ],
        action=("Keep my plan", _billing_link(site_url)),
    )


def plan_ended(*, to: str, key: str, plan: str, ended: float, timezone: str | None,
               payment_failed: bool, site_url: str = "",
               exports: SavedExports | None = None) -> Message:
    day = day_in(ended, timezone)
    why = " because payment failed" if payment_failed else ""
    apart = "Apart from the mix files below, anything" if exports else "Anything"
    return templates._message(
        to=to, kind="billing_plan_ended", key=key,
        subject=f"Your {SENDER_NAME} {plan} plan has ended",
        lines=[
            f"Your {plan} plan ended on {day}{why}. You're now on Free.",
            f"Your music and mixes are still here, and nothing has been deleted. {apart} over "
            "Free's limits stays as it is; you can choose a plan again whenever you like.",
            *([_exports_words(exports, timezone)] if exports else []),
        ],
        action=("See plans", _billing_link(site_url)),
    )


def plan_paused(*, to: str, key: str, plan: str, paused: float, timezone: str | None,
                site_url: str = "", exports: SavedExports | None = None) -> Message:
    """A pause is not an ending: the plan is kept and starts again, so it has its own words."""
    day = day_in(paused, timezone)
    return templates._message(
        to=to, kind="billing_plan_paused", key=key,
        subject=f"Your {SENDER_NAME} {plan} plan is paused",
        lines=[
            f"Your {plan} plan has been paused since {day}. It won't renew while it is paused, "
            "and you're on Free until it starts again.",
            "Your music and mixes are still here, and nothing has been deleted. The plan starts "
            "again by itself after the time chosen for the pause. You can start it sooner, or "
            "cancel it, from Plan & billing.",
            *([_exports_words(exports, timezone)] if exports else []),
        ],
        action=("Open Plan & billing", _billing_link(site_url)),
    )


def plan_now(*, to: str, key: str, plan: str, site_url: str = "") -> Message:
    return templates._message(
        to=to, kind="billing_plan_now", key=key,
        subject=f"Your {SENDER_NAME} plan is now {plan}",
        lines=[
            f"Your {SENDER_NAME} plan is now {plan}, and everything it includes is ready to use.",
            "Stripe sends your receipt separately. You can change or cancel your plan at any "
            "time from Plan & billing.",
        ],
        action=(f"Open {SENDER_NAME}", templates._link(site_url, "/")),
    )


def _owner(conn: Connection, workspace_id: str) -> tuple[str, str | None] | None:
    row = conn.execute(
        sa.select(users.c.email, users.c.email_verified, users.c.deleted_at, users.c.timezone)
        .select_from(workspaces.join(users, users.c.id == workspaces.c.owner_user_id))
        .where(workspaces.c.id == workspace_id)
    ).one_or_none()
    if row is None or row.deleted_at is not None or not row.email_verified:
        return None
    return (row.email, row.timezone) if valid_address(row.email) else None


def _latest_two(conn: Connection, workspace_id: str) -> list[sa.Row]:
    return list(conn.execute(
        sa.select(entitlement_snapshots)
        .where(entitlement_snapshots.c.workspace_id == workspace_id)
        .order_by(entitlement_snapshots.c.version.desc())
        .limit(2)
    ))


def _label(plan_id: str, version: int | None) -> str:
    return plans.plan_for(plan_id, version).label


def due(conn: Connection, now: float, site_url: str = "") -> list[Message]:
    """Every billing email due now. The caller sends each once by its key."""
    recent = sa.select(entitlement_snapshots.c.workspace_id).where(
        sa.or_(entitlement_snapshots.c.computed_at >= now - LOOKBACK_S,
               entitlement_snapshots.c.valid_until.between(now, now + ENDING_NOTICE_S))
    ).distinct()
    found: list[Message] = []
    for workspace_id in sorted(conn.execute(recent).scalars()):
        rows = _latest_two(conn, workspace_id)
        owner = _owner(conn, workspace_id)
        if not rows or owner is None:
            continue
        to, timezone = owner
        latest, before = rows[0], rows[1] if len(rows) > 1 else None
        fresh = latest.computed_at >= now - LOOKBACK_S
        if latest.plan_id != "free":
            label = _label(latest.plan_id, latest.plan_version)
            if fresh and latest.reason == "past_due_grace" and latest.valid_until:
                found.append(payment_failed(
                    to=to, key=f"billing_payment_failed:{workspace_id}:{int(latest.valid_until)}",
                    plan=label, until=latest.valid_until, timezone=timezone, site_url=site_url))
            if (latest.reason in _CANCELLING and latest.valid_until
                    and now < latest.valid_until <= now + ENDING_NOTICE_S):
                found.append(plan_ending(
                    to=to, key=f"billing_plan_ending:{workspace_id}:{int(latest.valid_until)}",
                    plan=label, ends=latest.valid_until, timezone=timezone, site_url=site_url))
            moved = before is None or before.plan_id != latest.plan_id
            if fresh and moved and latest.source == "stripe":
                found.append(plan_now(
                    to=to, key=f"billing_plan_now:{workspace_id}:{latest.version}",
                    plan=label, site_url=site_url))
        elif fresh and before is not None and before.plan_id != "free":
            failed = latest.reason in ("past_due_expired", "unpaid") or (
                before.reason == "past_due_grace")
            ended = before.valid_until if before.valid_until else latest.computed_at
            if before.reason in ("active", "trialing") and before.valid_until:
                ended = before.valid_until - RENEWAL_SLACK_SECONDS
            if latest.reason == "paused" and standing.pause_on():
                found.append(plan_paused(
                    to=to, key=f"billing_plan_paused:{workspace_id}:{latest.version}",
                    plan=_label(before.plan_id, before.plan_version), paused=min(ended, now),
                    timezone=timezone, site_url=site_url,
                    exports=saved_exports(conn, workspace_id)))
                continue
            found.append(plan_ended(
                to=to, key=f"billing_plan_ended:{workspace_id}:{latest.version}",
                plan=_label(before.plan_id, before.plan_version), ended=min(ended, now),
                timezone=timezone, payment_failed=failed, site_url=site_url,
                exports=saved_exports(conn, workspace_id)))
    return found


def on() -> bool:
    from selecta import flags

    return flags.on_if_known(FLAG)


__all__ = ["ENDING_NOTICE_S", "LOOKBACK_S", "SavedExports", "day_in", "due", "on",
           "payment_failed", "plan_ended", "plan_ending", "plan_now", "plan_paused",
           "saved_exports"]
