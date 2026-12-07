"""The add-on, pass and pack amounts read from Stripe with the plan prices (T-20261130-f0dc).

The fake Stripe of tests/test_cloud_live_prices.py answers; nothing touches the network."""

from __future__ import annotations

import json

import pytest
from support.clocks import Clock
from support.cloud_live_prices import PriceStripe, price

from selecta import flags
from selecta.billing import live_prices
from selecta.billing.live_prices import LivePrices

OFFERS = {"price_add100_m": {"offer": "storage_100", "interval": "month"},
          "price_add100_y": {"offer": "storage_100", "interval": "year"},
          "price_pass": {"offer": "party_pass"}}
PACKS = {"price_boost": {"units": 1_900_000, "label": "Boost"},
         "price_other": {"units": 10, "label": "Not one we name"}}


def one_off(price_id: str, amount: int, **changed) -> dict:
    found = price(price_id, amount, "month", type="one_time", recurring=None)
    found.update(changed)
    return found


@pytest.fixture
def stripe(monkeypatch) -> PriceStripe:
    from support.cloud_live_prices import PRICES_JSON

    monkeypatch.setenv("SELECTA_STRIPE_PRICES", PRICES_JSON)
    monkeypatch.setenv("SELECTA_STRIPE_OFFER_PRICES", json.dumps(OFFERS))
    monkeypatch.setenv("SELECTA_STRIPE_PACK_PRICES", json.dumps(PACKS))
    fake = PriceStripe()
    fake.prices.update({
        "price_add100_m": price("price_add100_m", 499, "month"),
        "price_add100_y": price("price_add100_y", 4900, "year"),
        "price_pass": one_off("price_pass", 499),
        "price_boost": one_off("price_boost", 399),
        "price_other": one_off("price_other", 100),
    })
    return fake


@pytest.fixture
def live(stripe) -> LivePrices:
    return LivePrices(client=lambda: stripe, enabled=lambda: True, clock=Clock(), background=False)


@pytest.fixture(autouse=True)
def _a_clean_memory():
    yield
    live_prices.use(None)
    flags.use(None)


def test_the_extras_are_read_with_the_plans_and_said_to_anyone(live, stripe):
    stripe.prices["price_pass"]["unit_amount"] = 599
    found = live.current()
    assert found.source == "stripe"
    assert found.extras == {"storage_100.month": 499, "storage_100.year": 4900,
                            "party_pass": 599, "pack.boost": 399}
    assert found.extra_pence("party_pass") == 599
    # not read (no price id set): the built-in amount stands
    assert found.extra_pence("storage_250.month") == 999
    assert found.public()["extras"]["party_pass"] == 599
    assert "price_" not in json.dumps(found.public())
    line = live_prices.drift_line(found)
    assert line == ("Stripe's prices differ from the built-in ones, and the site shows Stripe's: "
                    "Party Night Pass is GBP 5.99 in Stripe, GBP 4.99 built in. Update the "
                    "built-in prices to match.")


def test_an_extra_that_cannot_be_shown_keeps_its_built_in_amount_and_is_named(live, stripe):
    stripe.prices["price_add100_y"]["active"] = False
    stripe.prices["price_boost"]["recurring"] = {"interval": "month", "interval_count": 1}
    del stripe.prices["price_pass"]
    found = live.current()
    # the plan prices stand whatever an extra's price says
    assert found.source == "stripe" and found.reason is None
    assert found.extras == {"storage_100.month": 499}
    assert found.extra_pence("storage_100.year") == 4900
    line = live_prices.drift_line(found)
    assert line.startswith("Shown at the built-in amount: ")
    assert "100 GB add-on yearly (price_add100_y) is archived in Stripe" in line
    assert "the Boost pack (price_boost) is billed at a different interval" in line
    assert "Party Night Pass (price_pass) does not exist in this Stripe account" in line


def test_with_no_extras_set_nothing_more_is_asked(live, stripe, monkeypatch):
    monkeypatch.delenv("SELECTA_STRIPE_OFFER_PRICES")
    monkeypatch.delenv("SELECTA_STRIPE_PACK_PRICES")
    found = live.current()
    assert found.extras == {} and found.extra_problems == ()
    assert {arg for _, arg in stripe.calls} == {"price_std_m", "price_std_y", "price_pre_m",
                                                "price_pre_y"}
    assert live_prices.drift_line(found) is None


def test_plan_and_billing_reads_the_extras_this_process_holds(live, stripe):
    """The add-on, pass and pack routes ask `extra_now` (billing/offers_routes.py,
    billing/lucy_packs_routes.py): Stripe's amount once read, else the built-in one."""
    stripe.prices["price_boost"]["unit_amount"] = 449
    live_prices.use(live)
    assert live_prices.extra_now("party_pass") == 499  # first read: built in until it lands
    live.current()
    assert live_prices.extra_now(live_prices.pack_key(" boost ")) == 449
    assert live_prices.extra_now("storage_100.year") == 4900
    assert live_prices.pack_key("Not one we name") is None
    live_prices.use(LivePrices(enabled=lambda: False))
    assert live_prices.extra_now("pack.boost") == 399
