"""What SelectaDJ sells beside the plans (PR #210 Phase 6): storage add-ons, the Party Night Pass
and the named Lucy packs.

- **Storage add-ons** (100, 250 and 500 GB, monthly or yearly) are a second item on the plan's
  own subscription, so Stripe prorates a change and one invoice carries both. They are offered
  only to accounts with the hosted grant (`cloud.hosted_media`); local-first accounts never see
  them, because their music stays on their own devices. An add-on replaces the 5 GB trial
  locker of a v3 plan (`plans.TRIAL_LOCKER_BYTES`); it never deletes anything when it ends.
- **The Party Night Pass** is a one-off payment (Checkout in payment mode, like a Lucy pack). On
  Free or Plus it opens one room on Pro's terms within 24 hours of buying it
  (`billing.party_pass`).
- **Lucy packs** (Boost and Marathon) are sold on the existing prepaid path (`lucy_packs`,
  `SELECTA_STRIPE_PACK_PRICES`, flag `lucy.extra_usage`). Their units here are proposals for the
  owner (T-20261125-4771); the catalogue in the setting is what is sold.

Amounts here are the built-in prices the pages print. No price is created here and Stripe is
never asked: the Stripe price ids come from `SELECTA_STRIPE_OFFER_PRICES`, a JSON object of
price ids, for example `{"price_a": {"offer": "storage_100", "interval": "month"},
"price_b": {"offer": "party_pass"}}`. Unset, nothing here is on sale.
"""

from __future__ import annotations

import json
import logging
import os
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

import sqlalchemy as sa
from sqlalchemy.engine import Connection

from selecta.billing import plans
from selecta.billing.schema import subscriptions
from selecta.billing.stripe_sync import PricePlan, stripe_id

log = logging.getLogger(__name__)

PRICES_ENV = "SELECTA_STRIPE_OFFER_PRICES"
ADDON_FLAG = "billing.storage_addons"
PASS_FLAG = "billing.party_pass"
HOSTED_FLAG = "cloud.hosted_media"
INTERVALS = ("month", "year")
# A subscription in one of these still grants its plan, so its add-on counts too.
LIVE_STATUSES = ("active", "trialing", "past_due")


@dataclass(frozen=True)
class StorageAddon:
    id: str
    label: str
    storage_bytes: int
    month_pence: int
    year_pence: int

    def pence(self, interval: str) -> int:
        return self.month_pence if interval == "month" else self.year_pence


STORAGE_ADDONS: tuple[StorageAddon, ...] = (
    StorageAddon("storage_100", "100 GB", 100 * plans.GB, 499, 4_900),
    StorageAddon("storage_250", "250 GB", 250 * plans.GB, 999, 9_900),
    StorageAddon("storage_500", "500 GB", 500 * plans.GB, 1_799, 17_900),
)
ADDONS_BY_ID: Mapping[str, StorageAddon] = {addon.id: addon for addon in STORAGE_ADDONS}


@dataclass(frozen=True)
class PartyPass:
    id: str
    label: str
    pence: int
    hours: int
    # The plan whose room terms and features the pass's room runs on.
    room_plan: str
    # The plans that may buy one: a plan with no monthly room limit has no use for it.
    for_plans: frozenset[str]


PARTY_PASS = PartyPass(
    id="party_pass",
    label="Party Night Pass",
    pence=499,
    hours=24,
    room_plan="premium",
    for_plans=frozenset({"free", "standard"}),
)


@dataclass(frozen=True)
class PackOffer:
    id: str
    label: str
    pence: int
    # Usage units (millionths of a US dollar of Lucy). A proposal sized so a fully spent pack
    # keeps about half its price after VAT and fees (`usage.unit_economics`); the owner sets
    # the real ones (T-20261125-4771) in SELECTA_STRIPE_PACK_PRICES.
    units: int


LUCY_PACK_OFFERS: tuple[PackOffer, ...] = (
    PackOffer("boost", "Boost", 399, 1_900_000),
    PackOffer("marathon", "Marathon", 999, 5_000_000),
)


# The price setting ------------------------------------------------------------------------


@dataclass(frozen=True)
class OfferPrice:
    offer: str
    interval: str | None  # month or year for an add-on; None for the one-off pass


def parse_offer_prices(data: Any) -> dict[str, OfferPrice]:
    """The setting from decoded JSON. Raises ValueError naming the first entry that is wrong."""
    if not isinstance(data, Mapping):
        raise ValueError("The offer prices must be a JSON object of price ids.")
    found: dict[str, OfferPrice] = {}
    for price_id, entry in data.items():
        if not isinstance(price_id, str) or not price_id.startswith("price_"):
            raise ValueError(f"{price_id!r} is not a Stripe price id.")
        if not isinstance(entry, Mapping):
            raise ValueError(f"Price {price_id} needs an object naming its offer.")
        offer = entry.get("offer")
        if offer in ADDONS_BY_ID:
            interval = entry.get("interval", "month")
            if interval not in INTERVALS:
                raise ValueError(f"Price {price_id} has interval {interval!r}.")
            found[price_id] = OfferPrice(str(offer), str(interval))
        elif offer == PARTY_PASS.id:
            found[price_id] = OfferPrice(PARTY_PASS.id, None)
        else:
            raise ValueError(f"Price {price_id} names {offer!r}, which is not an offer.")
    return found


def offer_prices(environ: Mapping[str, str] | None = None) -> dict[str, OfferPrice]:
    """The offers on sale. Empty when the setting is unset, empty or does not parse."""
    # lucy_packs.catalogue reads its own setting the same way, with its own parser and warning
    raw = (os.environ if environ is None else environ).get(PRICES_ENV, "").strip()
    if not raw:
        return {}
    try:
        return parse_offer_prices(json.loads(raw))
    except (ValueError, TypeError):
        log.warning("%s does not parse; no add-on or pass is on sale.", PRICES_ENV)
        return {}


def price_id_for(
    offer: str, interval: str | None = None, prices: Mapping[str, OfferPrice] | None = None
) -> str | None:
    """The Stripe price that sells an offer (at an interval, for an add-on), or None."""
    prices = offer_prices() if prices is None else prices
    for price_id, price in prices.items():
        if price.offer == offer and price.interval == interval:
            return price_id
    return None


# Which plan price Checkout charges ----------------------------------------------------------


def checkout_price(prices: Mapping[str, PricePlan], plan_id: str, interval: str) -> str | None:
    """The price Checkout charges for a plan: the current catalogue version's, else the newest
    older one, never a version that is not released yet. Two prices at one version: the first
    the map names, as before."""
    current = plans.plan_for(plan_id).version
    best: tuple[str, int] | None = None
    for price_id, price in prices.items():
        if price.plan_id != plan_id or price.interval != interval:
            continue
        if price.plan_version > current:
            continue
        if best is None or price.plan_version > best[1]:
            best = (price_id, price.plan_version)
    return None if best is None else best[0]


# The add-on on a subscription ---------------------------------------------------------------


@dataclass(frozen=True)
class HeldAddon:
    addon: StorageAddon
    interval: str
    item_id: str | None
    price_id: str
    subscription_id: str | None


def _items(sub: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    return list((sub.get("items") or {}).get("data") or [])


def addon_in(sub: Mapping[str, Any], prices: Mapping[str, OfferPrice]) -> HeldAddon | None:
    """The storage add-on on one Stripe subscription, the largest when it somehow has two."""
    best: HeldAddon | None = None
    for item in _items(sub):
        price_id = stripe_id(item.get("price") or item.get("plan"))
        price = prices.get(price_id or "")
        addon = ADDONS_BY_ID.get(price.offer) if price else None
        if addon is None or price is None or price.interval is None:
            continue
        if best is None or addon.storage_bytes > best.addon.storage_bytes:
            best = HeldAddon(addon, price.interval, stripe_id(item.get("id")), str(price_id),
                             stripe_id(sub.get("id")))
    return best


def held_addon(
    conn: Connection, workspace_id: str, prices: Mapping[str, OfferPrice] | None = None
) -> HeldAddon | None:
    """The add-on on the workspace's live subscription, as Stripe last told us."""
    prices = offer_prices() if prices is None else prices
    if not prices:
        return None
    rows: Iterable[Any] = conn.execute(
        sa.select(subscriptions.c.raw).where(
            subscriptions.c.workspace_id == workspace_id,
            subscriptions.c.status.in_(LIVE_STATUSES),
        )
    ).scalars()
    found: HeldAddon | None = None
    for raw in rows:
        held = addon_in(raw or {}, prices)
        if held is not None and (found is None or held.addon.storage_bytes
                                 > found.addon.storage_bytes):
            found = held
    return found


def storage_limit(conn: Connection, workspace_id: str, plan: plans.Plan) -> int:
    """The workspace's hosted storage limit: staff's own number for this account when it has one
    (`admin.account_limits`), else what its plan and add-on give (`plan_storage_limit`)."""
    from selecta.admin import account_limits

    own = account_limits.own_limit(conn, workspace_id, account_limits.STORAGE)
    return plan_storage_limit(conn, workspace_id, plan) if own is None else int(own)


def plan_storage_limit(conn: Connection, workspace_id: str, plan: plans.Plan) -> int:
    """The plan's own storage limit, or, on a plan whose storage comes from an add-on, the
    add-on's size when it holds one (the trial locker when it doesn't)."""
    if not plan.storage_from_addon:
        return plan.storage_bytes
    held = held_addon(conn, workspace_id)
    return plan.storage_bytes if held is None else max(plan.storage_bytes,
                                                       held.addon.storage_bytes)


def apply_storage_limit(conn: Connection, workspace_id: str) -> None:
    """Set the workspace's storage limit from its plan now, its add-on on a plan whose storage
    comes from one, and staff's own number for the account when it has one. Every path that
    changes a plan (webhooks, maintenance, staff overrides) sets the limit through here."""
    from selecta.billing import stripe_sync
    from selecta.usage import quota

    entitlement = stripe_sync.effective_entitlement(conn, workspace_id)
    plan = plans.plan_for(entitlement.plan_id, entitlement.plan_version)
    quota.set_limit(conn, workspace_id, plan,
                    limit_bytes=storage_limit(conn, workspace_id, plan))


def yearly_saving_pence(month_pence: int, year_pence: int) -> int:
    """What paying yearly saves against twelve monthly payments, from the real prices; 0 when
    it saves nothing."""
    return max(0, month_pence * 12 - year_pence)


def public_catalogue() -> dict[str, Any]:
    """The built-in amounts, for the pages and for the unit economics."""
    return {
        "currency": "gbp",
        "storage_addons": [
            {
                "id": addon.id,
                "label": addon.label,
                "storage_bytes": addon.storage_bytes,
                "month": addon.month_pence,
                "year": addon.year_pence,
                "yearly_saving": yearly_saving_pence(addon.month_pence, addon.year_pence),
            }
            for addon in STORAGE_ADDONS
        ],
        "party_pass": {
            "id": PARTY_PASS.id,
            "label": PARTY_PASS.label,
            "price": PARTY_PASS.pence,
            "hours": PARTY_PASS.hours,
        },
        "lucy_packs": [
            {"id": pack.id, "label": pack.label, "price": pack.pence} for pack in LUCY_PACK_OFFERS
        ],
    }


__all__ = [
    "ADDONS_BY_ID",
    "ADDON_FLAG",
    "HOSTED_FLAG",
    "LUCY_PACK_OFFERS",
    "PARTY_PASS",
    "PASS_FLAG",
    "PRICES_ENV",
    "STORAGE_ADDONS",
    "HeldAddon",
    "OfferPrice",
    "PackOffer",
    "PartyPass",
    "StorageAddon",
    "addon_in",
    "apply_storage_limit",
    "checkout_price",
    "held_addon",
    "offer_prices",
    "parse_offer_prices",
    "price_id_for",
    "public_catalogue",
    "plan_storage_limit",
    "storage_limit",
    "yearly_saving_pence",
]
