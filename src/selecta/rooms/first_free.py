"""The first room is on us (owner decision 2026-11-26, to-do T-20261126-528f).

A workspace whose plan has no Rooms may open ONE room on the Rooms plan's own terms (the same
guest cap, length and request rate, read from the plan catalogue, never copied here), free, with
no card, once. It is counted in events, not days: nothing runs out before the party.

Flag `rooms.first_free`. Off, nothing here grants or says anything and Rooms are locked for those
plans exactly as before.

How it stays honest and hard to game:

- The room is spent the moment it opens, in the transaction that makes the room
  (`claim`, called from `lifecycle.open_room`), so two presses at once open one room and a room
  that fails to open spends nothing.
- It stays spent whatever happens to the room: closed early, timed out, purged. The row in
  `room_free_grants` has no tie to the room's own row.
- One per workspace, one per person who owns a workspace, and one per verified email (a keyed
  hash, with any `+tag` taken off, so an alias of the same mailbox is the same host). A claim one
  of those refuses is remembered for the workspace (`note_spent`), so it is told "used" from then
  on rather than invited again.
- The owner's email must be verified, the same rule new accounts already meet before anything
  that costs (docs/saas/12-security-privacy-legal.md, 12.6). Staff rules on `rooms.first_free`
  (a kill switch, a minimum account age, off for named accounts) apply as to any flag, because
  the grant is decided through the same targeting as the rest of the account's features.
- An organisation (a business workspace) has its own venue rooms and never gets one.
- Every claim writes one audit row (`rooms.first_free.claimed`), ids only.

With `rooms.first_free_memory` on (off by default), the email's keyed hash is also kept in
`room_free_spent`, which outlives the account: someone who erases their account and signs up
again with the same email has still had their free room. That keeps something after erasure, so
it waits for the privacy notice to say so (to-do T-20261129-7a91).

While the free room is available or open, the workspace is entitled to the Rooms plan's `rooms`
flags (`extra_flags`), so every gate, every guest feature and every page treats it as a host with
Rooms. For a day after the room ends (`AFTERGLOW_SECONDS`) those flags stay, so the host, their
guests and a paired screen can still read tonight in numbers; opening another room is refused
throughout with `free_room_used`.
"""

from __future__ import annotations

import hashlib
import hmac
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import sqlalchemy as sa
from sqlalchemy.engine import Connection, Engine

from selecta import flags
from selecta.authz import audit
from selecta.billing import plans
from selecta.identity.schema import users, workspaces
from selecta.persistence import db_now, new_id, transaction
from selecta.rooms.errors import Refusal, RoomError
from selecta.rooms.ports import RoomEntitlement
from selecta.rooms.schema import LIVE_ROOM_STATUSES, room_free_grants, room_free_spent, rooms

FLAG = "rooms.first_free"
MEMORY_FLAG = "rooms.first_free_memory"
KEEP_FLAG = "rooms.keep_opening_features"
AVAILABLE, IN_USE, USED = "available", "in_use", "used"
# How long after the free room ends its host keeps the Rooms flags, to read how the night went.
AFTERGLOW_SECONDS = 24 * 3600.0
CLAIMED = "rooms.first_free.claimed"
# What the host's open pages hear, so the account is read again (the site refreshes on any
# `entitlement.` event).
EVENT = "entitlement.first_room"
# A workspace kind that never gets a free room: an organisation has venue rooms of its own.
NEVER = "business"
# A second press while the free room is open. The usual words ("End it to open another") would
# not be true of it.
OPEN_WORDS = "Your free room is already open."


@dataclass(frozen=True)
class FirstRoom:
    """Where a workspace stands with its free room."""

    state: str  # available, in_use or used
    room_id: str | None = None  # the free room, once there is one
    ended_at: float | None = None  # when it ended, while its row is still there

    def glowing(self, now: float) -> bool:
        """Used, and ended so recently that its host still has the Rooms flags."""
        return (
            self.state == USED
            and self.ended_at is not None
            and now - self.ended_at < AFTERGLOW_SECONDS
        )


class SpentElsewhere(RoomError):
    """The owner or their email has had a free room in another workspace."""

    def __init__(self) -> None:
        super().__init__(Refusal.FREE_ROOM_USED)


def concerns(flag_id: str) -> bool:
    """Whether a flag is one the free room can grant."""
    return flag_id == "rooms" or flag_id.startswith("rooms.")


def includes_rooms(plan: plans.Plan) -> bool:
    return plan.rooms is not None and "rooms" in plan.flags and plan.rooms.open_rooms >= 1


def rooms_plan(version: int | None = None) -> plans.Plan | None:
    """The cheapest plan with Rooms, of the current catalogue or of one version: the free room
    has its features (and, before v3, its terms)."""
    plan = plans.rooms_plan(version)
    return plan if plan is not None and includes_rooms(plan) else None


def room_flags(version: int | None = None) -> frozenset[str]:
    """The Rooms flags of the plan that has Rooms (of that catalogue version)."""
    plan = rooms_plan(version)
    return frozenset() if plan is None else frozenset(f for f in plan.flags if concerns(f))


def look(conn: Connection, workspace_id: str) -> FirstRoom | None:
    """The workspace's free room, from the ledger alone. None for a workspace that never gets
    one. The caller has already checked the flag and that the plan has no Rooms."""
    grant, room = room_free_grants, rooms
    row = conn.execute(
        sa.select(
            workspaces.c.kind,
            grant.c.id.label("grant_id"),
            grant.c.room_id,
            room.c.status,
            room.c.ended_at,
        )
        .select_from(
            workspaces.outerjoin(grant, grant.c.workspace_id == workspaces.c.id).outerjoin(
                room, sa.and_(room.c.id == grant.c.room_id, room.c.workspace_id == workspaces.c.id)
            )
        )
        .where(workspaces.c.id == workspace_id)
    ).first()
    if row is None or row.kind == NEVER:
        return None
    if row.grant_id is None:
        return FirstRoom(AVAILABLE)
    if row.status in LIVE_ROOM_STATUSES:
        return FirstRoom(IN_USE, row.room_id)
    return FirstRoom(USED, row.room_id, row.ended_at)


def extra_flags(
    conn: Connection,
    workspace_id: str,
    plan: plans.Plan,
    flag_on: Callable[[], bool],
    now: float,
) -> tuple[frozenset[str], FirstRoom | None]:
    """The flags the free room adds to the plan's own, and where the free room stands.

    Two more come with them, whatever the free room says: flags an older plan version never
    gated (`plans.grandfathered_flags`, so v2 Premium keeps what v3 gives only to Pro), and
    Pro's room flags while a Party Night Pass is live (`tiers.pass_flags`), and the Rooms
    flags the workspace's running room opened with (`opened_with`), so a plan that drops while
    a room runs takes nothing from that room until it ends (T-20261130-b4c0).

    `flag_on` says whether `rooms.first_free` is on for this account; it is only asked when the
    plan has no Rooms, and the ledger is only read when it says yes."""
    from selecta.rooms import tiers

    kept = (
        plans.grandfathered_flags(plan)
        | tiers.pass_flags(conn, workspace_id, plan, now)
        | opened_with(conn, workspace_id)
    )
    if includes_rooms(plan) or not flag_on():
        return kept, None
    found = look(conn, workspace_id)
    if found is None:
        return kept, None
    granted = found.state in (AVAILABLE, IN_USE) or found.glowing(now)
    return (kept | room_flags(plan.version) if granted else kept), found


def opened_with(conn: Connection, workspace_id: str) -> frozenset[str]:
    """The Rooms flags the workspace's open or locked room opened with, while it runs. Empty
    with `rooms.keep_opening_features` off, or with no room running."""
    try:
        if not flags.on(KEEP_FLAG):
            return frozenset()
    except KeyError:
        return frozenset()
    raw = conn.execute(
        sa.select(rooms.c.settings).where(
            rooms.c.workspace_id == workspace_id, rooms.c.status.in_(LIVE_ROOM_STATUSES)
        )
    ).scalar()
    found = (raw or {}).get("opened_with") if isinstance(raw, dict) else None
    if not isinstance(found, list):
        return frozenset()
    return frozenset(f for f in found if isinstance(f, str) and concerns(f))


def free_terms(own: plans.Plan | None = None) -> plans.RoomsAllowance | None:
    """The terms the free room runs on: the host plan's own free-room terms (v3), else those
    of the cheapest plan with Rooms of the same version (v1, v2)."""
    if own is not None and own.rooms is None and own.first_free_room is not None:
        return own.first_free_room
    plan = rooms_plan(None if own is None else own.version)
    return None if plan is None else plan.rooms


def entitlement(
    conn: Connection, workspace_id: str, own: plans.Plan | None = None
) -> RoomEntitlement:
    """What `lifecycle.open_room` is told for a workspace whose plan has no Rooms. `own` is that
    plan; without it the current catalogue's terms are used."""
    with_rooms = rooms_plan(None if own is None else own.version)
    allowance = free_terms(own)
    found = look(conn, workspace_id) if with_rooms is not None and flags.on(FLAG) else None
    if with_rooms is None or allowance is None or found is None:
        return RoomEntitlement(allowed=False)
    if found.state != AVAILABLE:
        return RoomEntitlement(allowed=False, first_free_state=found.state)
    return RoomEntitlement(
        allowed=True,
        max_guests=allowance.max_guests,
        max_hours=float(allowance.max_hours),
        renders_per_hour=allowance.request_renders_per_hour,
        first_free=True,
        first_free_state=AVAILABLE,
        room_flags=room_flags(None if own is None else own.version),
    )


def terms(found: FirstRoom | None, own: plans.Plan | None = None) -> dict[str, Any] | None:
    """The free room as the host's pages are told it: its state, the terms it runs on, and the
    plan that has Rooms after it."""
    plan = rooms_plan(None if own is None else own.version)
    allowance = free_terms(own)
    if found is None or plan is None or allowance is None:
        return None
    return {
        "state": found.state,
        "plan": plan.id,
        "plan_label": plan.label,
        "max_guests": allowance.max_guests,
        "max_hours": allowance.max_hours,
    }


def owner_key(email: str, pepper: bytes) -> str:
    """An email as the ledger keeps it: keyed with the rooms pepper, so it can't be reversed by
    trying addresses without it. Case, width and a `+tag` don't make a new mailbox."""
    text = unicodedata.normalize("NFKC", email).strip().casefold()
    local, at, domain = text.rpartition("@")
    if at:
        text = f"{local.split('+', 1)[0] or local}@{domain}"
    return hmac.new(pepper, f"first-room:{text}".encode(), hashlib.sha256).hexdigest()


def _inserted(conn: Connection, statement: sa.Executable) -> bool:
    """Run an insert in a savepoint. False if a unique rule refused it; the transaction lives."""
    try:
        with conn.begin_nested():
            conn.execute(statement)
    except sa.exc.IntegrityError:
        return False
    return True


def claim(conn: Connection, pepper: bytes, workspace_id: str, room_id: str, now: float) -> None:
    """Spend the workspace's free room on `room_id`, inside the transaction that opens it.

    Raises `RoomError` when it can't be spent: the email isn't verified, the room is already
    open (a second press), or it has been used, here (`FREE_ROOM_USED`) or by the same person or
    email elsewhere (`SpentElsewhere`). Any of them rolls the room back with it."""
    owner = conn.execute(
        sa.select(
            workspaces.c.kind,
            workspaces.c.owner_user_id,
            users.c.email,
            users.c.email_verified,
        )
        .select_from(workspaces.join(users, users.c.id == workspaces.c.owner_user_id))
        .where(workspaces.c.id == workspace_id)
    ).first()
    if owner is None or owner.kind == NEVER:
        raise RoomError(Refusal.NOT_PREMIUM)
    if not owner.email or not owner.email_verified:
        raise RoomError(Refusal.VERIFY_EMAIL)
    key = owner_key(owner.email, pepper)
    remembering = flags.on(MEMORY_FLAG)
    spent = room_free_spent
    known = sa.select(spent.c.owner_key).where(spent.c.owner_key == key)
    if remembering and conn.execute(known).first() is not None:
        raise SpentElsewhere
    grant = room_free_grants
    values = {
        "id": new_id(),
        "workspace_id": workspace_id,
        "owner_user_id": owner.owner_user_id,
        "owner_key": key,
        "room_id": room_id,
        "claimed_at": now,
    }
    if not _inserted(conn, sa.insert(grant).values(**values)):
        mine = conn.execute(
            sa.select(grant.c.room_id).where(grant.c.workspace_id == workspace_id)
        ).first()
        if mine is None:
            raise SpentElsewhere
        live = conn.execute(
            sa.select(rooms.c.id).where(
                rooms.c.workspace_id == workspace_id, rooms.c.status.in_(LIVE_ROOM_STATUSES)
            )
        ).first()
        if live:
            raise RoomError(Refusal.ALREADY_OPEN, OPEN_WORDS)
        raise RoomError(Refusal.FREE_ROOM_USED)
    if remembering:
        _inserted(conn, sa.insert(spent).values(owner_key=key, spent_at=now))
    audit.record(
        conn,
        action=CLAIMED,
        result=audit.AuditResult.SUCCESS,
        actor_id=owner.owner_user_id,
        resource_type="room",
        resource_id=room_id,
        workspace_id=workspace_id,
    )


def note_spent(engine: Engine, workspace_id: str, now: float | None = None) -> None:
    """Remember that this workspace's claim was refused because its owner or their email has had
    a free room elsewhere. Its pages then say "used" instead of inviting it again. The row names
    no owner and no room, so it takes nobody else's place."""
    with transaction(engine, workspace_id) as conn:
        at = db_now(conn) if now is None else float(now)
        _inserted(
            conn,
            sa.insert(room_free_grants).values(
                id=new_id(), workspace_id=workspace_id, claimed_at=at
            ),
        )


def is_free_room(conn: Connection, workspace_id: str, room_id: str) -> bool:
    """Whether this room is the workspace's free one."""
    if not flags.on(FLAG):
        return False
    grant = room_free_grants
    return (
        conn.execute(
            sa.select(grant.c.id).where(
                grant.c.workspace_id == workspace_id, grant.c.room_id == room_id
            )
        ).first()
        is not None
    )


def remember_spent(engine: Engine) -> int:
    """With `rooms.first_free_memory` on, copy every spent email key into the list that outlives
    its account, so switching the flag on also covers rooms hosted before. Part of the regular
    Rooms sweep; it looks across workspaces, so it runs as a system transaction."""
    if not flags.on(MEMORY_FLAG):
        return 0
    grant, spent = room_free_grants, room_free_spent
    missing = sa.select(grant.c.owner_key, grant.c.claimed_at).where(
        grant.c.owner_key.is_not(None),
        ~sa.exists().where(spent.c.owner_key == grant.c.owner_key),
    )
    with transaction(engine) as conn:
        return conn.execute(
            sa.insert(spent).from_select(["owner_key", "spent_at"], missing)
        ).rowcount


__all__ = [
    "AFTERGLOW_SECONDS",
    "AVAILABLE",
    "CLAIMED",
    "EVENT",
    "FLAG",
    "IN_USE",
    "MEMORY_FLAG",
    "OPEN_WORDS",
    "USED",
    "FirstRoom",
    "SpentElsewhere",
    "claim",
    "concerns",
    "entitlement",
    "extra_flags",
    "free_terms",
    "includes_rooms",
    "is_free_room",
    "look",
    "note_spent",
    "owner_key",
    "remember_spent",
    "room_flags",
    "rooms_plan",
    "terms",
]
