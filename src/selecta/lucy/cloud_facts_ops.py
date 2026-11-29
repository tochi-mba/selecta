"""Product facts as two read operations of Cloud Lucy's bundle: `plans.list` and `account.me`.

Both answer from `cloud_facts.Facts`, the one record of what is true for an account now (plan
names, live prices, Lucy's level, devices, Rooms and the free first room, how the allowance
comes back). Nothing is typed here that the record does not hold, so an answer cannot drift
from the Account page: a price is words made from the live price list, never a number in this
file.

The turn gives the record to its data port (`CloudData(ctx, facts=facts)`). A turn that did
not is told so in one plain sentence; nothing is guessed from defaults.

`cloud_ops` registers these through `register(builder, guarded)`. They are kept small on
purpose: every word of an operation is sent to the model on every turn, so a plan row carries
its facts in its label and there are no extra standard operations for it.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from pydantic import BaseModel, ConfigDict
from weftai import FieldSpec, collection, value
from weftai.schema.spec import array_schema, object_schema, string_schema

from selecta import flags
from selecta.billing.live_prices import money
from selecta.lucy import cloud_facts
from selecta.lucy.cloud_facts import Facts, PlanFact
from selecta.lucy.cloud_port import Refused
from selecta.rooms import first_free

NO_FACTS = ("SelectaDJ could not read the plans just now. Say you aren't sure and point to "
            "the Account page.")
NO_FACTS_PERSON = "SelectaDJ could not read the plans just now. The Account page has them."
"""What the step's card shows the person for `NO_FACTS`, which speaks to the model."""
FREE = "free"
ROOMS_INCLUDED = "included"
ROOMS_NOT_INCLUDED = "not included"
ROOMS_FIRST_FREE = "not included; the first room is free, once"
ROOMS_OFF = "not available on this account"
FIRST_ROOM = {
    "available": "not included; the first room is free and has not been used",
    "in_use": "not included; the free first room is open now",
    "used": "not included; the free first room has been used",
}
FEATURES = (("devices", "devices_on"), ("remote control", "remote_control_on"),
            ("rooms", "rooms_on"), ("proposals", "proposals_on"))
"""What `account.me` can list as switched on, and the `Facts` field that says so."""


class PlanRow(BaseModel):
    """One plan as Lucy may state it. Prices are words, so no figure is ever recomputed."""

    model_config = ConfigDict(frozen=True)

    name: str
    monthly: str
    yearly: str
    lucy: str
    rooms: str
    devices: int
    playing: int
    yours: bool = False


def ordinal(day: int) -> str:
    """1 is "1st", 2 is "2nd", 11 is "11th"."""
    suffix = "th" if 10 <= day % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(day % 10, "th")
    return f"{day}{suffix}"


def _price(pence: int, per: str) -> str:
    return f"{money(pence)} a {per}" if pence else FREE


def _first_room_offered() -> bool:
    try:
        return bool(flags.on(first_free.FLAG))
    except KeyError:  # a build whose registry has no such flag has no free room
        return False


def _plan_rooms(facts: Facts, plan: PlanFact) -> str:
    """Rooms on one plan, in words. The account's own plan says where its free room stands."""
    if plan.rooms:
        return ROOMS_INCLUDED
    if plan.id == facts.plan_id:
        return FIRST_ROOM.get(facts.first_room or "", ROOMS_NOT_INCLUDED)
    return (ROOMS_FIRST_FREE if facts.rooms_plan_id and _first_room_offered()
            else ROOMS_NOT_INCLUDED)


def plan_rows(facts: Facts) -> list[PlanRow]:
    """Every current plan, cheapest first, as rows."""
    return [
        PlanRow(
            name=plan.label, monthly=_price(plan.month_pence, "month"),
            yearly=_price(plan.year_pence, "year"), lucy=plan.lucy_level,
            rooms=_plan_rooms(facts, plan), devices=plan.devices_signed_in,
            playing=plan.devices_playing, yours=plan.id == facts.plan_id,
        )
        for plan in facts.plans
    ]


def _plan_label(row: PlanRow) -> str:
    price = row.monthly if row.monthly == row.yearly else f"{row.monthly} or {row.yearly}"
    return (f"{row.name}{' (their plan)' if row.yours else ''}: {price}; Lucy is "
            f"\"{row.lucy}\"; Rooms {row.rooms}; {row.devices} devices signed in, "
            f"{row.playing} playing at a time")


Plans = collection(
    "plans",
    PlanRow,
    label=_plan_label,
    key=lambda row: row.name,
    description="SelectaDJ's plans, cheapest first.",
    fields=lambda _ctx: [
        FieldSpec("name", lambda row: row.name),
        FieldSpec("monthly", lambda row: row.monthly, aliases=("price",)),
        FieldSpec("yearly", lambda row: row.yearly),
        FieldSpec("lucy", lambda row: row.lucy),
        FieldSpec("rooms", lambda row: row.rooms),
        FieldSpec("devices", lambda row: row.devices),
        FieldSpec("playing", lambda row: row.playing),
        FieldSpec("yours", lambda row: row.yours),
    ],
)

ACCOUNT = value(object_schema({
    "plan": string_schema(), "lucy": string_schema(), "allowance": string_schema(),
    "rooms": string_schema(), "on": array_schema(string_schema()),
}))


def allowance_words(facts: Facts) -> str:
    """How this account's share of Lucy comes back. Never a number of turns or units."""
    if facts.allowance == cloud_facts.WINDOWS:
        return ("a share for each five-hour session and a larger one for each week; both "
                "come back on their own")
    return f"a share for each month; it comes back on the {ordinal(facts.month_reset_day)}"


def account(facts: Facts) -> dict[str, Any]:
    """This account, as `account.me` answers."""
    own = facts.plan()
    if not facts.rooms_on:
        rooms = ROOMS_OFF
    elif own is None:
        rooms = ROOMS_NOT_INCLUDED
    else:
        rooms = _plan_rooms(facts, own)
    return {
        "plan": own.label if own else "not known; the Account page names it",
        "lucy": own.lucy_level if own else "not known",
        "allowance": allowance_words(facts),
        "rooms": rooms,
        "on": [name for name, field in FEATURES if getattr(facts, field)],
    }


def _facts(run: Any) -> Facts:
    for holder in (getattr(run.ctx, "data", None), run.ctx):
        found = getattr(holder, "facts", None)
        if isinstance(found, Facts):
            return found
    raise Refused(NO_FACTS, person=NO_FACTS_PERSON)


def _plans(run: Any) -> list[PlanRow]:
    return plan_rows(_facts(run))


def _me(run: Any) -> dict[str, Any]:
    return account(_facts(run))


def register(builder: Any, guarded: Callable[[Any], Any]) -> None:
    """Add the two facts operations to a bundle that is being built."""
    builder.define(
        "plans.list",
        "SelectaDJ's plans: prices, Lucy's level, Rooms, devices. Never state a price "
        "from memory.",
        object_schema({}), Plans, guarded(_plans), title="Looking at the plans",
        family="other",
    )
    builder.define(
        "account.me",
        "This person's own plan, Lucy's level, allowance, free room and the features "
        "that are on.",
        object_schema({}), ACCOUNT, guarded(_me), title="Looking at your account",
        family="other",
    )


__all__ = ["ACCOUNT", "FEATURES", "NO_FACTS", "PlanRow", "Plans", "account",
           "allowance_words", "ordinal", "plan_rows", "register"]
