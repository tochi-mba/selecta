"""Room quotas and caps by plan (plan catalogue v3, PR #210 Phase 6).

What a host may open is read from the plan catalogue, never copied here:

- **Plus** opens `rooms_per_month` Hangout Rooms a calendar month (UTC), each up to its guest cap
  and length. Rooms opened with a Party Night Pass, and the one free room, don't count.
- **Pro** has no monthly limit.
- **Free** has its one free room (`first_free`), on Free's own free-room terms in v3.
- **A Party Night Pass** (`billing.party_pass`) on Free or Plus opens one room on Pro's terms
  within its 24 hours. A live pass is used before the plan's own rooms, since the host paid for
  that night.

A refusal names the plan or the pass that opens more. Nothing here touches a room that is
already running: its guest cap and length were copied into it when it opened
(`RoomSettings.within`), and a monthly count, a pass that runs out or a plan change only decide
whether the next room may open.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

import sqlalchemy as sa
from sqlalchemy.engine import Connection

from selecta import flags
from selecta.billing import offers, party_pass, plans
from selecta.rooms import first_free
from selecta.rooms.errors import Refusal
from selecta.rooms.ports import RoomEntitlement
from selecta.rooms.schema import room_free_grants, rooms


def month_bounds(now: float) -> tuple[float, float]:
    """The start and end of the calendar month (UTC) holding `now`."""
    moment = dt.datetime.fromtimestamp(now, dt.UTC)
    start = moment.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    following = (start + dt.timedelta(days=32)).replace(day=1)
    return start.timestamp(), following.timestamp()


def opened_this_month(conn: Connection, workspace_id: str, now: float) -> int:
    """Rooms the plan's monthly number counts: opened this calendar month, leaving out the free
    room and rooms opened with a Party Night Pass."""
    start, end = month_bounds(now)
    found = conn.execute(
        sa.select(rooms.c.id).where(
            rooms.c.workspace_id == workspace_id,
            rooms.c.created_at >= start,
            rooms.c.created_at < end,
        )
    ).scalars().all()
    if not found:
        return 0
    free = set(
        conn.execute(
            sa.select(room_free_grants.c.room_id).where(
                room_free_grants.c.workspace_id == workspace_id,
                room_free_grants.c.room_id.is_not(None),
            )
        ).scalars()
    )
    passed = party_pass.pass_room_ids(conn, workspace_id)
    return sum(1 for room_id in found if room_id not in free and room_id not in passed)


def pass_on() -> bool:
    try:
        return flags.on(offers.PASS_FLAG)
    except KeyError:
        return False


def pass_plan() -> plans.Plan:
    """The plan whose room a Party Night Pass opens: Pro, at the current version."""
    return plans.plan_for(offers.PARTY_PASS.room_plan)


def _with_rooms_label() -> str:
    plan_id = plans.unlocking_plan("rooms")
    return plans.plan_for(plan_id).label if plan_id else "a paid plan"


def _pass_words() -> str:
    return " A Party Night Pass opens one Pro room for tonight." if pass_on() else ""


def monthly_words(plan: plans.Plan) -> str:
    """Why a plan with a monthly number of rooms can't open another this month."""
    allowance = plan.rooms
    count = 0 if allowance is None else allowance.rooms_per_month or 0
    rooms_said = "room" if count == 1 else "rooms"
    pro = pass_plan().label
    return (
        f"You've opened this month's {count} {plan.label} {rooms_said}. They come back on the "
        f"1st, and {pro} has no monthly limit." + _pass_words()
    )


def free_room_used_words() -> str:
    """Why a plan without Rooms can't open another once its free room is spent."""
    return f"You've hosted your free room. Rooms come with {_with_rooms_label()}." + _pass_words()


def opening_flags(plan: plans.Plan) -> frozenset[str]:
    """The Rooms flags a room opened on this plan runs with, older versions' included."""
    return frozenset(
        f for f in plan.flags | plans.grandfathered_flags(plan) if first_free.concerns(f)
    )


def _allowed(terms: plans.RoomsAllowance, plan: plans.Plan, **extra: Any) -> RoomEntitlement:
    return RoomEntitlement(
        allowed=True,
        max_guests=terms.max_guests,
        max_hours=float(terms.max_hours),
        renders_per_hour=terms.request_renders_per_hour,
        room_flags=opening_flags(plan),
        **extra,
    )


def _live_pass(conn: Connection, workspace_id: str, plan: plans.Plan, now: float) -> bool:
    if not pass_on() or plan.id not in offers.PARTY_PASS.for_plans:
        return False
    found = party_pass.look(conn, workspace_id, now)
    return found is not None and found.state == party_pass.READY


def entitlement(
    conn: Connection, workspace_id: str, plan: plans.Plan, now: float
) -> RoomEntitlement:
    """What `lifecycle.open_room` is told: may a room open now, on which terms, and if not,
    which words say why."""
    if _live_pass(conn, workspace_id, plan, now):
        terms = pass_plan().rooms
        if terms is not None:
            return _allowed(terms, pass_plan(), party_pass=True)
    allowance = plan.rooms
    if allowance is not None and first_free.includes_rooms(plan):
        limit = allowance.rooms_per_month
        if limit is None or opened_this_month(conn, workspace_id, now) < limit:
            return _allowed(allowance, plan)
        return RoomEntitlement(
            allowed=False, refusal=Refusal.MONTHLY_ROOMS_USED.value, message=monthly_words(plan)
        )
    found = first_free.entitlement(conn, workspace_id, plan)
    if not found.allowed and found.first_free_state == first_free.USED and plan.version >= 3:
        return RoomEntitlement(
            allowed=False, first_free_state=first_free.USED, message=free_room_used_words()
        )
    return found


def pass_flags(conn: Connection, workspace_id: str, plan: plans.Plan, now: float) -> frozenset:
    """Pro's room flags while the workspace's Party Night Pass is unspent, its room is open, or
    that room ended under a day ago. Empty for a plan that can't use a pass."""
    if not pass_on() or plan.id not in offers.PARTY_PASS.for_plans:
        return frozenset()
    found = party_pass.look(conn, workspace_id, now)
    if found is None or not found.grants_flags(now):
        return frozenset()
    return frozenset(f for f in pass_plan().flags if first_free.concerns(f))


def standing(
    conn: Connection, workspace_id: str, plan: plans.Plan, now: float
) -> dict[str, Any] | None:
    """What the room pages are told of the host's plan from v3 on: the rooms it opens this
    month, the size of each, what a room can do, and a Party Night Pass. None for a plan before
    v3 with no pass, so those answers stay exactly as before."""
    held = party_pass.look(conn, workspace_id, now) if pass_on() else None
    if plan.version < 3 and held is None:
        return None
    terms = plans.rooms_terms(plan)
    limit = None if plan.rooms is None else plan.rooms.rooms_per_month
    end = month_bounds(now)[1]
    return {
        "plan": plan.id,
        "plan_label": plan.label,
        "rooms_per_month": limit,
        "opened_this_month": opened_this_month(conn, workspace_id, now) if limit else None,
        "resets_at": end if limit else None,
        "max_guests": None if terms is None else terms.max_guests,
        "max_hours": None if terms is None else terms.max_hours,
        "features": {
            feature: plans.room_feature(plan, feature) for feature in plans.ROOM_FEATURE_FLAGS
        },
        "party_pass": party_pass.public(held),
        "pass_for_sale": pass_on() and plan.id in offers.PARTY_PASS.for_plans,
    }


__all__ = [
    "entitlement",
    "free_room_used_words",
    "month_bounds",
    "monthly_words",
    "opened_this_month",
    "pass_flags",
    "pass_plan",
    "standing",
]
