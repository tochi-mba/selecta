"""The product facts Lucy is told, read from the code that owns each one.

Her prompt used to carry these by hand: the plan names and prices, her level on each plan, how
her allowance comes back, how many devices sign in, which plan has Rooms. Each could change in
its owner and leave the prompt saying something untrue. `Facts` is a plain record of them and
`load` reads it for one account at one moment:

| Fact | Owner |
|---|---|
| plan names, device counts, which plans have Rooms | `billing.plans` (the plan catalogue) |
| Lucy's level on each plan | `usage.meters.lucy_tier` (what the settings page shows) |
| prices | `billing.live_prices` (Stripe, or the built-in catalogue) |
| monthly or session-and-week allowance | `ai.usage_mode` and the meter's read model |
| the day a monthly allowance comes back | `ai.allowance.month_resets_at` |
| whether devices, remote control and Rooms are on for this account | flag targeting |
| the free first room: available, in use, used | `rooms.first_free`, as `/api/account` says it |
| what her tools return about a song | `lucy.cloud_tools.SONG_DETAILS` |

There are no sentences here. `cloud_prompt.instructions(facts)` turns a `Facts` into words, and
anything else that needs the same facts (typed operations, another runtime) reads the record.
Flags are decided for the person given, or for the workspace's owner when none is, through the
same layers as the account's own pages: the build, the plan, staff rules and the person's choices.
"""

from __future__ import annotations

import datetime as dt
import os
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import sqlalchemy as sa
from sqlalchemy.engine import Connection, Engine

from selecta import flags
from selecta.ai import usage_mode
from selecta.ai.allowance import month_key, month_resets_at
from selecta.billing import live_prices, plans, stripe_sync
from selecta.flags import cloud_gate, matching, targeting
from selecta.flags.matching import Context
from selecta.flags.rules import RulesCache, user_preferences
from selecta.identity.schema import users, workspaces
from selecta.lucy import cloud_limits, cloud_tools
from selecta.persistence import db_now, transaction
from selecta.rooms import first_free
from selecta.usage import meters

MONTH = "month"
"""A share for each calendar month."""
WINDOWS = "windows"
"""A share for each session and a larger one for each week (`lucy.usage_windows`)."""

DEVICES_FLAG = "devices"
REMOTE_CONTROL_FLAG = "devices.remote_control"


@dataclass(frozen=True)
class PlanFact:
    """One plan as the catalogue has it now, with its price."""

    id: str
    label: str
    lucy_level: str
    month_pence: int
    year_pence: int
    rooms: bool
    devices_signed_in: int
    devices_playing: int


@dataclass(frozen=True)
class Facts:
    """What is true for one account now. Every field has an owner named in the module notes."""

    plan_id: str
    """The plan this account is on."""
    plans: tuple[PlanFact, ...]
    """Every current plan, cheapest first."""
    prices_source: str = "catalogue"
    """`stripe` when the prices were read from Stripe, else `catalogue` (the built-in ones)."""
    allowance: str = MONTH
    """`MONTH` or `WINDOWS`: how this account's share of Lucy is measured."""
    month_reset_day: int = 1
    """The day of the month a monthly allowance comes back."""
    devices_on: bool = True
    remote_control_on: bool = True
    """Whether any signed-in device may choose what plays."""
    rooms_on: bool = True
    """Whether Rooms would be on for this account if its plan had them: false when the build, a
    staff rule or the person's own choice switches Rooms off."""
    rooms_plan_id: str | None = None
    """The cheapest plan that includes Rooms; None when no plan does."""
    first_room: str | None = None
    """Where this account's one free room stands: `available`, `in_use` or `used`. None when
    its plan has Rooms, or the free room is not offered to it."""
    proposals_on: bool = True
    """The person's own Lucy setting: whether she may propose mixes."""
    song_details: tuple[str, ...] = cloud_tools.SONG_DETAILS
    """What her tools return about a song, in words."""

    def plan(self, plan_id: str | None = None) -> PlanFact | None:
        """One plan by id; this account's own when no id is given."""
        wanted = self.plan_id if plan_id is None else plan_id
        return next((plan for plan in self.plans if plan.id == wanted), None)


def plan_facts(prices: live_prices.PriceList | None = None) -> tuple[PlanFact, ...]:
    """The current plans, cheapest first, priced from `prices` (the built-in ones when None)."""
    prices = live_prices.catalogue() if prices is None else prices
    found = []
    for plan in sorted(plans.current_plans(), key=lambda item: item.rank):
        priced = plan.id in prices.amounts
        found.append(
            PlanFact(
                id=plan.id,
                label=plan.label,
                lucy_level=meters.lucy_tier(plan),
                month_pence=prices.pence(plan.id, "month") if priced else 0,
                year_pence=prices.pence(plan.id, "year") if priced else 0,
                rooms=first_free.includes_rooms(plan),
                devices_signed_in=plan.devices_signed_in,
                devices_playing=plan.devices_playing,
            )
        )
    return tuple(found)


def _rooms_plan_id() -> str | None:
    plan = first_free.rooms_plan()
    return None if plan is None else plan.id


def defaults() -> Facts:
    """The facts with no account to ask: the default plan, the built-in prices, a monthly
    allowance and every feature on. For tests and for anything that only needs the catalogue."""
    return Facts(
        plan_id=plans.DEFAULT_PLAN, plans=plan_facts(), rooms_plan_id=_rooms_plan_id()
    )


def _who(conn: Connection, workspace_id: str, user_id: str | None) -> Any | None:
    """The person flags are decided for: the one given, else the workspace's owner."""
    if user_id is None:
        user_id = conn.scalar(
            sa.select(workspaces.c.owner_user_id).where(workspaces.c.id == workspace_id)
        )
    if user_id is None:
        return None
    return conn.execute(
        sa.select(users.c.id, users.c.created_at).where(users.c.id == user_id)
    ).first()


def read(
    conn: Connection,
    workspace_id: str,
    now: float,
    *,
    user_id: str | None = None,
    rules: usage_mode.Rules | None = None,
    proposals_on: bool = True,
    prices: live_prices.PriceList | None = None,
) -> Facts:
    """The facts for one workspace at `now`, inside the caller's transaction."""
    entitlement = stripe_sync.effective_entitlement(conn, workspace_id, now)
    plan = plans.plan_for(entitlement.plan_id, entitlement.plan_version)
    person = _who(conn, workspace_id, user_id)
    context = Context(
        environment=os.environ.get("SELECTA_ENV", "production"),
        mode="cloud",
        workspace_id=workspace_id,
        user_id=None if person is None else person.id,
        plan=plan.id,
        plan_version=plan.version,
        account_age_days=(
            None if person is None else max(0.0, (now - float(person.created_at)) / 86_400)
        ),
    )
    if isinstance(rules, RulesCache):
        rules.refresh_if_stale(conn)
        snapshot: Any = rules.snapshot_for(conn)
    else:
        snapshot = matching.EMPTY if rules is None else rules
    inputs = {
        "build_states": flags.effective(),
        "rules": snapshot,
        "entitled": plan.flags,
        "plan_gated": plans.plan_gated_flags(),
        "user_prefs": {} if person is None else user_preferences(conn, person.id),
        "now": now,
    }

    def on(flag_id: str) -> bool:
        try:
            return targeting.decide(flag_id, context, **inputs).on
        except KeyError:  # a build whose registry has no such flag has no such feature
            return False

    rooms_on, free_room = cloud_gate.rooms_standing(conn, context, plan, inputs)
    enforced = usage_mode.mode_for(conn, workspace_id, rules, now) == usage_mode.ENFORCED
    windows = enforced and bool(
        cloud_limits.state_words(cloud_limits.enforced_meter(conn, workspace_id, now=now))
    )
    resets = dt.datetime.fromtimestamp(month_resets_at(month_key(now, "UTC"), "UTC"), dt.UTC)
    prices = live_prices.current() if prices is None else prices
    return Facts(
        plan_id=plan.id,
        plans=plan_facts(prices),
        prices_source=prices.source,
        allowance=WINDOWS if windows else MONTH,
        month_reset_day=resets.day,
        devices_on=on(DEVICES_FLAG),
        remote_control_on=on(REMOTE_CONTROL_FLAG),
        rooms_on=rooms_on,
        rooms_plan_id=_rooms_plan_id(),
        first_room=None if free_room is None else free_room.state,
        proposals_on=proposals_on,
    )


def load(
    engine: Engine,
    workspace_id: str,
    clock: Callable[[], float] | None = None,
    *,
    user_id: str | None = None,
    rules: usage_mode.Rules | None = None,
    proposals_on: bool = True,
    prices: live_prices.PriceList | None = None,
) -> Facts:
    """The facts for one workspace now, in its own short transaction. `clock` gives the time
    (epoch seconds); without one the database's clock is used, as the rest of a turn does."""
    with transaction(engine, workspace_id) as conn:
        now = db_now(conn) if clock is None else float(clock())
        return read(
            conn, workspace_id, now, user_id=user_id, rules=rules,
            proposals_on=proposals_on, prices=prices,
        )


__all__ = ["MONTH", "WINDOWS", "Facts", "PlanFact", "defaults", "load", "plan_facts", "read"]
