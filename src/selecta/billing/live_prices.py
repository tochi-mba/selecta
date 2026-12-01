"""The plan prices as Stripe has them now, with the built-in catalogue as the fallback.

Checkout charges whatever the Stripe prices named in `SELECTA_STRIPE_PRICES` say. The landing
page, the plan cards and Lucy used to print their own copy of those amounts, so a price changed in
Stripe (a new price id in the setting, a price archived, its tax behaviour changed) went unnoticed
and the page could say one price while Checkout charged another. This module reads each of those
prices from Stripe (`unit_amount`, `currency`, `recurring.interval`, `active`, `tax_behavior`) and
gives one price list to all three (flag `billing.live_prices`).

Rules:

- **Never wait on Stripe to draw a page.** `current()` answers from memory. A list older than
  `TTL_SECONDS` is still served while one background read replaces it (one read at a time, however
  many requests arrive). Only a process with nothing in memory yet may wait, and only for the
  short `wait` the caller allows; the site has already drawn the built-in prices by then.
- **Any doubt means the built-in catalogue.** No key, no price map, Stripe refusing or down with
  nothing read before, a missing or archived price, a currency that is not GBP, an interval that
  does not match the price map, an amount that is not a whole positive number: the answer is the
  built-in prices with `source: "catalogue"`, and the reason is logged once (not once a request).
  No plan is ever hidden. Checkout is not changed by any of this: it still uses the Stripe price,
  which is why staff are told what Checkout would do (`drift_line`).
- **Stripe briefly unreachable keeps the last good list**, for up to `KEEP_SECONDS`.
- **"Prices include VAT" is only true when Stripe says so on every price**: `tax_behavior` is
  `inclusive` on all of them. `unspecified` rests on the Stripe account's default, which this
  code cannot read, so it is never claimed.
- A `price.*` webhook drops the list (`invalidate`), so the next read asks Stripe again. That
  reaches the API process the webhook landed on; the others catch up within `TTL_SECONDS`.

The built-in amounts match `STRIPE_TEST_CATALOG` in `setup_cloud_catalog.py` (what `setup_cloud.py`
creates in Stripe) and `web/src/cloud/prices.ts`; tests hold the three together.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any

from selecta.billing import plans
from selecta.billing.stripe_sync import PricePlan, StripeRefused, StripeUnavailable, parse_price_map

log = logging.getLogger(__name__)

FLAG = "billing.live_prices"
CURRENCY = "gbp"
TTL_SECONDS = 600.0
"""How long a list read from Stripe is served before it is read again."""
RETRY_SECONDS = 60.0
"""How long a failed read is kept before Stripe is asked again."""
KEEP_SECONDS = 24 * 3600.0
"""How long the last good list outlives Stripe being unreachable."""
STRIPE_TIMEOUT_SECONDS = 4.0
"""The most one request to Stripe may take; four prices are read, in the background."""
FIRST_READ_WAIT_SECONDS = 2.0
"""The most the prices route waits for a process's very first read."""

PAID = ("standard", "premium")
INTERVALS = ("month", "year")
# The built-in prices in pence. Free is always 0 and is never asked of Stripe.
CATALOGUE: Mapping[str, Mapping[str, int]] = MappingProxyType(
    {
        "free": MappingProxyType({"month": 0, "year": 0}),
        "standard": MappingProxyType({"month": 699, "year": 5900}),
        "premium": MappingProxyType({"month": 1299, "year": 10900}),
    }
)
# The v3 built-in prices (Plus and Pro, flag `billing.plans_v3`): what is shown once v3 is the
# current catalogue and Stripe's own cannot be read.
CATALOGUE_V3: Mapping[str, Mapping[str, int]] = MappingProxyType(
    {
        "free": MappingProxyType({"month": 0, "year": 0}),
        "standard": MappingProxyType({"month": 799, "year": 6900}),
        "premium": MappingProxyType({"month": 1499, "year": 12900}),
    }
)
PLAN_ORDER = ("free", "standard", "premium")


def built_in() -> Mapping[str, Mapping[str, int]]:
    """The built-in prices of the current catalogue version."""
    return CATALOGUE_V3 if plans.current_version() >= 3 else CATALOGUE

# Why the built-in prices are being shown, for the log and for staff. `{price}` is the plan,
# interval and Stripe price id the problem is with, when it is about one price. Each says what
# Checkout would do, because Checkout still uses the price in Stripe whatever the site shows.
REASON_WORDS = {
    "flag_off": "live prices are switched off (billing.live_prices)",
    "pending": "Stripe has not been read yet in this process",
    "not_configured": "the Stripe key or SELECTA_STRIPE_PRICES is not set, so Checkout is closed",
    "price_map": (
        "SELECTA_STRIPE_PRICES names no price for {price}, so Checkout cannot start for it"
    ),
    "stripe_refused": (
        "Stripe refused the request (check the key and the price ids); Checkout is likely to be "
        "refused too"
    ),
    "stripe_unavailable": "Stripe could not be reached",
    "missing": (
        "{price} does not exist in this Stripe account or mode, so Checkout would fail on it"
    ),
    "inactive": "{price} is archived in Stripe, so Checkout would fail on it",
    "currency": (
        "{price} is not in GBP in Stripe, so Checkout would charge in a currency the site does "
        "not show"
    ),
    "interval": (
        "{price} is billed at a different interval in Stripe than SELECTA_STRIPE_PRICES says, so "
        "Checkout would bill at Stripe's interval, not the one the site shows"
    ),
    "amount": (
        "{price} has no single fixed amount in Stripe (tiered or metered), so Checkout would "
        "charge something the site cannot show"
    ),
}


def reason_words(reason: str | None, price: str | None = None) -> str:
    words = REASON_WORDS.get(reason or "", reason or "unknown")
    return words.replace("{price}", price or "a price")


@dataclass(frozen=True)
class PriceList:
    """The plan prices in pence. `source` is `stripe` only when every price was read and passed."""

    source: str
    amounts: Mapping[str, Mapping[str, int]]
    includes_vat: bool = False
    reason: str | None = None
    """Why the built-in prices are being served; None when `source` is `stripe`."""
    price: str | None = None
    """The price the reason is about ("Standard yearly (price_123)"), for staff. Never public."""
    read_at: float = 0.0

    def pence(self, plan_id: str, interval: str = "month") -> int:
        return int(self.amounts[plan_id][interval])

    def public(self) -> dict[str, Any]:
        """What anyone may read: the amounts, where they came from and the VAT answer."""
        return {
            "source": self.source,
            "currency": CURRENCY,
            "prices_include_vat": self.includes_vat,
            # which catalogue the amounts belong to, so a page compares them with its own
            "catalogue_version": plans.current_version(),
            "plans": [
                {
                    "id": plan_id,
                    "name": plans.plan_for(plan_id).label,
                    "month": self.pence(plan_id, "month"),
                    "year": self.pence(plan_id, "year"),
                }
                for plan_id in PLAN_ORDER
            ],
        }


def catalogue(reason: str | None = None, price: str | None = None) -> PriceList:
    return PriceList("catalogue", built_in(), reason=reason, price=price)


class Unusable(Exception):
    """Stripe answered, and a price cannot be shown. `reason` is a key of `REASON_WORDS`."""

    def __init__(self, reason: str, price: str | None = None) -> None:
        super().__init__(reason)
        self.reason = reason
        self.price = price


def configured(environ: Mapping[str, str] | None = None) -> dict[tuple[str, str], str] | None:
    """The price id Checkout uses for each paid plan and interval (`offers.checkout_price`, as
    `/api/billing/checkout` picks it), or None when the setting cannot be read."""
    env = os.environ if environ is None else environ
    try:
        price_map: dict[str, PricePlan] = parse_price_map(
            json.loads(env.get("SELECTA_STRIPE_PRICES", "") or "{}")
        )
    except (ValueError, TypeError):
        return None
    from selecta.billing import offers

    found: dict[tuple[str, str], str] = {}
    for plan_id in PAID:
        for interval in INTERVALS:
            price_id = offers.checkout_price(price_map, plan_id, interval)
            if price_id is not None:
                found[(plan_id, interval)] = price_id
    return found


def read(client: Any, wanted: Mapping[tuple[str, str], str], now: float) -> PriceList:
    """Read every price from Stripe and check it. Raises `Unusable` when one cannot be shown and
    `StripeUnavailable` when Stripe did not answer."""
    amounts: dict[str, dict[str, int]] = {"free": {"month": 0, "year": 0}}
    inclusive = True
    for plan_id in PAID:
        amounts[plan_id] = {}
        for interval in INTERVALS:
            price_id = wanted.get((plan_id, interval))
            named = f"{plans.plan_for(plan_id).label} {interval}ly"
            if not price_id:
                raise Unusable("price_map", named)
            named = f"{named} ({price_id})"
            price = client._get(f"/v1/prices/{price_id}", [])
            if not isinstance(price, Mapping):
                raise Unusable("missing", named)
            if price.get("active") is not True:
                raise Unusable("inactive", named)
            if str(price.get("currency") or "").lower() != CURRENCY:
                raise Unusable("currency", named)
            recurring = price.get("recurring")
            recurring = recurring if isinstance(recurring, Mapping) else {}
            if recurring.get("interval") != interval or recurring.get("interval_count", 1) != 1:
                raise Unusable("interval", named)
            amount = price.get("unit_amount")
            if isinstance(amount, bool) or not isinstance(amount, int) or amount <= 0:
                raise Unusable("amount", named)
            amounts[plan_id][interval] = amount
            inclusive = inclusive and price.get("tax_behavior") == "inclusive"
    frozen = MappingProxyType({key: MappingProxyType(value) for key, value in amounts.items()})
    return PriceList("stripe", frozen, includes_vat=inclusive, read_at=now)


def _flag_on() -> bool:
    from selecta import flags

    try:
        return flags.on(FLAG)
    except KeyError:
        return False


def _stripe_client() -> Any | None:
    key = os.environ.get("SELECTA_STRIPE_SECRET_KEY", "").strip()
    if not key:
        return None
    from selecta.billing.webhooks import HttpStripeClient

    return HttpStripeClient(
        key,
        api_version=os.environ.get("SELECTA_STRIPE_API_VERSION"),
        timeout=STRIPE_TIMEOUT_SECONDS,
    )


@dataclass
class LivePrices:
    """One process's memory of the price list. Thread safe; one read of Stripe at a time."""

    client: Callable[[], Any | None] = _stripe_client
    enabled: Callable[[], bool] = _flag_on
    clock: Callable[[], float] = time.monotonic
    background: bool = True
    """False runs a refresh on the calling thread: for tests, which then need no waiting."""
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)
    _kept: PriceList | None = field(default=None, repr=False)
    _good: PriceList | None = field(default=None, repr=False)
    _expires: float = field(default=0.0, repr=False)
    _reading: threading.Event | None = field(default=None, repr=False)
    _logged: str | None = field(default="never", repr=False)

    def current(self, wait: float = 0.0) -> PriceList:
        """The price list to show now. Never waits when there is anything in memory; with nothing
        yet, waits at most `wait` seconds for the first read and then gives the catalogue."""
        if not self.enabled():
            return catalogue("flag_off")
        with self._lock:
            kept, fresh = self._kept, self.clock() < self._expires
            if kept is not None and fresh:
                return kept
            reading = self._reading
            start = reading is None
            if reading is None:
                reading = self._reading = threading.Event()
        if start:
            if self.background:
                threading.Thread(
                    target=self._refresh, args=(reading,), name="live-prices", daemon=True
                ).start()
            else:
                self._refresh(reading)
        if kept is not None and self.background:
            return kept  # stale, still shown while the read above replaces it
        if wait > 0 or not self.background:
            reading.wait(wait if self.background else None)
            with self._lock:
                if self._kept is not None:
                    return self._kept
        return catalogue("pending")

    def invalidate(self) -> None:
        """Forget the list (a price changed in Stripe): the next read asks Stripe again, and a
        read already on its way, which may have seen the price before it changed, is not kept."""
        with self._lock:
            self._kept = self._good = None
            self._expires = 0.0
            self._reading = None

    def _refresh(self, done: threading.Event) -> None:
        try:
            result = self._ask()
        except Exception:  # a read must never take a request down with it
            log.exception("Reading live prices failed unexpectedly")
            result = catalogue("stripe_unavailable")
        now = self.clock()
        with self._lock:
            if result.source == "stripe":
                self._good = result
            elif (
                result.reason == "stripe_unavailable"
                and self._good is not None
                and now - self._good.read_at < KEEP_SECONDS
            ):
                result = self._good  # Stripe is briefly out of reach: the last good list stands
            if self._reading is done:  # not forgotten by `invalidate` meanwhile
                self._kept = result
                self._expires = now + (TTL_SECONDS if result.reason is None else RETRY_SECONDS)
                self._reading = None
            said, self._logged = self._logged, result.reason
        done.set()
        if result.reason != said:  # once per change, not once a request
            if result.reason is None:
                log.info("Plan prices are read from Stripe.")
            else:
                log.warning(
                    "Showing the built-in plan prices: %s.",
                    reason_words(result.reason, result.price),
                )

    def _ask(self) -> PriceList:
        wanted = configured()
        client = self.client()
        if client is None or not wanted:
            return catalogue("not_configured")
        try:
            return read(client, wanted, self.clock())
        except Unusable as problem:
            return catalogue(problem.reason, problem.price)
        except StripeRefused:
            return catalogue("stripe_refused")
        except StripeUnavailable:
            return catalogue("stripe_unavailable")


_live = LivePrices()


def current(wait: float = 0.0) -> PriceList:
    return _live.current(wait)


def invalidate() -> None:
    _live.invalidate()


def use(live: LivePrices | None = None) -> LivePrices:
    """Replace this process's memory (tests), or with None start a clean one."""
    global _live
    _live = live or LivePrices()
    return _live


def on_stripe_event(event: Mapping[str, Any]) -> None:
    """Called for every verified Stripe webhook: a change to any price drops the list."""
    if str(event.get("type") or "").startswith("price."):
        invalidate()


def money(pence: int) -> str:
    """Pence as Lucy and staff are told it: 699 is "GBP 6.99" and 5900 is "GBP 59"."""
    pounds, rest = divmod(int(pence), 100)
    return f"GBP {pounds}.{rest:02d}" if rest else f"GBP {pounds}"


def drift_line(prices: PriceList | None = None) -> str | None:
    """One plain line for staff when what the site shows is not the built-in catalogue, or when
    live prices are on and could not be read. None when there is nothing to notice."""
    prices = current(wait=FIRST_READ_WAIT_SECONDS) if prices is None else prices
    if prices.reason in ("flag_off", "pending"):
        return None
    if prices.source != "stripe":
        why = reason_words(prices.reason, prices.price)
        return f"The site is showing the built-in plan prices, not Stripe's: {why}."
    changed = [
        f"{plans.plan_for(plan_id).label} {interval}ly is {money(prices.pence(plan_id, interval))}"
        f" in Stripe, {money(built_in()[plan_id][interval])} built in"
        for plan_id in PAID
        for interval in INTERVALS
        if prices.pence(plan_id, interval) != built_in()[plan_id][interval]
    ]
    if not changed:
        return None
    return (
        "Stripe's prices differ from the built-in ones, and the site shows Stripe's: "
        + "; ".join(changed)
        + ". Update the built-in prices to match."
    )


def install_routes(app: Any) -> None:
    """`GET /api/billing/prices`: the plan prices for anyone, signed in or not (the landing page
    shows them). It carries no account data, so shared caches may keep it for a minute."""
    from fastapi.responses import JSONResponse

    @app.get("/api/billing/prices")
    def billing_prices():
        return JSONResponse(
            current(wait=FIRST_READ_WAIT_SECONDS).public(),
            headers={"Cache-Control": "public, max-age=60"},
        )


__all__ = [
    "CATALOGUE", "CATALOGUE_V3", "FLAG", "LivePrices", "PriceList", "catalogue", "configured",
    "current",
    "drift_line", "install_routes", "invalidate", "money", "on_stripe_event", "read",
    "reason_words", "built_in", "use",
]
