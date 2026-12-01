"""The Party Night Pass (PR #210 Phase 6, flag `billing.party_pass`): crediting and spending.

One one-off payment, through Checkout in payment mode as a Lucy pack is, buys one room on Pro's
terms for a host on Free or Plus. The pass lasts 24 hours from when it was paid
(`offers.PARTY_PASS.hours`); the room it opens runs its full Pro length even when the pass's
24 hours end while it is on. Nothing ends a running room.

- Credited by the Stripe webhook (`credit_from_refs`), keyed by the payment intent, so a webhook
  that arrives twice credits once. Only a session of the Stripe customer we made for the
  workspace can credit it.
- Spent in the transaction that opens the room (`claim`), so two presses open one room and a
  room that fails to open spends nothing.
- While a pass is unspent and unexpired, or its room is open, or for a day after that room ends
  (to read how the night went), the workspace has Pro's room flags (`room_flags_now`).
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import sqlalchemy as sa
from sqlalchemy.engine import Connection

from selecta.billing import offers
from selecta.billing.schema import insert_ignore, party_passes, stripe_customers
from selecta.billing.stripe_sync import stripe_id
from selecta.persistence import new_id

log = logging.getLogger(__name__)

KIND = "party_pass"  # the `kind` metadata on a pass's Checkout session
LIFETIME_SECONDS = offers.PARTY_PASS.hours * 3600.0
# How long after the pass's room ends its host keeps Pro's room flags, as with the free room.
AFTERGLOW_SECONDS = 24 * 3600.0
READY, IN_USE, USED, EXPIRED = "ready", "in_use", "used", "expired"

_passes = party_passes.c


@dataclass(frozen=True)
class PassState:
    """The workspace's newest pass and where it stands."""

    state: str  # ready, in_use, used or expired
    pass_id: str
    expires_at: float
    room_id: str | None = None
    room_ended_at: float | None = None

    def grants_flags(self, now: float) -> bool:
        if self.state in (READY, IN_USE):
            return True
        return (
            self.state == USED
            and self.room_ended_at is not None
            and now - self.room_ended_at < AFTERGLOW_SECONDS
        )


def session_refs(session: Mapping[str, Any]) -> dict[str, Any]:
    """What crediting needs from a Checkout session, for `webhooks.event_refs`. Empty unless the
    session is a pass purchase: payment mode, with our own `kind` in its metadata."""
    metadata = session.get("metadata") or {}
    if session.get("mode") != "payment" or metadata.get("kind") != KIND:
        return {}
    return {
        "kind": KIND,
        "payment": stripe_id(session.get("payment_intent")),
        "price": metadata.get("price_id"),
        "paid": session.get("payment_status") == "paid",
    }


def credit(conn: Connection, *, workspace_id: str, payment_id: str, now: float) -> bool:
    """Credit one pass for one payment. False when that payment was already credited."""
    return insert_ignore(
        conn,
        party_passes,
        {
            "id": new_id(),
            "workspace_id": workspace_id,
            "payment_id": payment_id,
            "bought_at": now,
            "expires_at": now + LIFETIME_SECONDS,
            "room_id": None,
            "used_at": None,
            "created_at": now,
        },
        ["payment_id"],
    )


def credit_from_refs(
    conn: Connection, refs: Mapping[str, Any], now: float
) -> tuple[str, str | None]:
    """Apply a stored pass event: `("processed", None)` once the payment has its pass, else
    `("ignored", reason)`. Never raises for a bad event and never asks Stripe."""
    workspace_id, payment_id = refs.get("workspace"), refs.get("payment")
    if not refs.get("paid"):
        return "ignored", "The pass session is not paid."
    if not workspace_id or not payment_id:
        return "ignored", "The pass session names no workspace or no payment."
    price = offers.offer_prices().get(str(refs.get("price")))
    if price is None or price.offer != offers.PARTY_PASS.id:
        log.warning("A paid pass session names a price that is not the pass's.")
        return "ignored", "The pass session's price is not the Party Night Pass."
    owned = conn.execute(
        sa.select(stripe_customers.c.workspace_id).where(
            stripe_customers.c.workspace_id == workspace_id,
            stripe_customers.c.stripe_customer_id == refs.get("customer"),
        )
    ).first()
    if owned is None:
        log.warning("A paid pass session's customer does not belong to its workspace.")
        return "ignored", "The pass session's customer does not belong to its workspace."
    credit(conn, workspace_id=workspace_id, payment_id=payment_id, now=now)
    return "processed", None


def look(conn: Connection, workspace_id: str, now: float) -> PassState | None:
    """The pass that matters now: an unspent live one first, else the newest spent one (its room
    may still be on), else the newest. None when the workspace never bought one."""
    from selecta.rooms.schema import LIVE_ROOM_STATUSES, rooms

    rows = conn.execute(
        sa.select(_passes.id, _passes.expires_at, _passes.room_id, rooms.c.status,
                  rooms.c.ended_at)
        .select_from(party_passes.outerjoin(rooms, sa.and_(
            rooms.c.id == _passes.room_id, rooms.c.workspace_id == _passes.workspace_id)))
        .where(_passes.workspace_id == workspace_id)
        .order_by(_passes.bought_at.desc(), _passes.id.desc())
        .limit(20)
    ).all()
    if not rows:
        return None
    for row in rows:
        if row.room_id is None and float(row.expires_at) > now:
            return PassState(READY, row.id, float(row.expires_at))
    spent = next((row for row in rows if row.room_id is not None), None)
    if spent is not None:
        if spent.status in LIVE_ROOM_STATUSES:
            return PassState(IN_USE, spent.id, float(spent.expires_at), spent.room_id)
        ended = None if spent.ended_at is None else float(spent.ended_at)
        state = PassState(USED, spent.id, float(spent.expires_at), spent.room_id, ended)
        if state.grants_flags(now) or rows[0].id == spent.id:
            return state
    newest = rows[0]
    return PassState(EXPIRED, newest.id, float(newest.expires_at), newest.room_id)


def claim(conn: Connection, workspace_id: str, room_id: str, now: float) -> bool:
    """Spend the workspace's live pass on `room_id`, inside the transaction that opens it. One
    guarded update, so two presses at once spend one pass. False when none was live."""
    live = conn.execute(
        sa.select(_passes.id)
        .where(_passes.workspace_id == workspace_id, _passes.room_id.is_(None),
               _passes.expires_at > now)
        .order_by(_passes.expires_at, _passes.id)
        .limit(1)
    ).scalar_one_or_none()
    if live is None:
        return False
    took = conn.execute(
        sa.update(party_passes)
        .where(_passes.id == live, _passes.room_id.is_(None), _passes.expires_at > now)
        .values(room_id=room_id, used_at=now)
        .returning(_passes.id)
    ).first()
    return took is not None


def pass_room_ids(conn: Connection, workspace_id: str) -> set[str]:
    """Rooms opened with a pass, which a plan's monthly count leaves out."""
    return {
        str(room_id)
        for room_id in conn.execute(
            sa.select(_passes.room_id).where(
                _passes.workspace_id == workspace_id, _passes.room_id.is_not(None)
            )
        ).scalars()
    }


def public(state: PassState | None) -> dict[str, Any] | None:
    """The pass as the host's pages are told it."""
    if state is None:
        return None
    return {"state": state.state, "expires_at": state.expires_at, "room_id": state.room_id}


__all__ = [
    "AFTERGLOW_SECONDS",
    "EXPIRED",
    "IN_USE",
    "KIND",
    "LIFETIME_SECONDS",
    "READY",
    "USED",
    "PassState",
    "claim",
    "credit",
    "credit_from_refs",
    "look",
    "pass_room_ids",
    "public",
    "session_refs",
]
