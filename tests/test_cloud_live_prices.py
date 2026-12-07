"""The plan prices read from Stripe (flag `billing.live_prices`, billing/live_prices.py).

A fake Stripe answers `GET /v1/prices/{id}`; nothing here touches the network. The memory is
run on the calling thread (`background=False`) so a read is finished when `current()` returns,
except where the test is about the background read itself.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from test_cloud_billing_fakes import WEBHOOK_SECRET, FakeStripe, event, sign

from selecta import flags, ratelimit
from selecta.billing import api as billing_api
from selecta.billing import live_prices
from selecta.billing.live_prices import CATALOGUE, LivePrices
from selecta.billing.stripe_sync import StripeRefused
from selecta.identity.tokens import Claims

ROOT = Path(__file__).parent.parent
IDS = {
    ("standard", "month"): "price_std_m",
    ("standard", "year"): "price_std_y",
    ("premium", "month"): "price_pre_m",
    ("premium", "year"): "price_pre_y",
}
PRICES_JSON = json.dumps(
    {price_id: {"plan": plan, "interval": interval} for (plan, interval), price_id in IDS.items()}
)


def price(price_id: str, amount: int, interval: str, **changed) -> dict:
    """A Stripe Price object, as `GET /v1/prices/{id}` returns it."""
    found = {
        "id": price_id, "object": "price", "active": True, "currency": "gbp",
        "unit_amount": amount, "type": "recurring", "tax_behavior": "unspecified",
        "recurring": {"interval": interval, "interval_count": 1},
    }
    found.update(changed)
    return found


class PriceStripe(FakeStripe):
    """FakeStripe plus the prices, read the way `HttpStripeClient._get` reads them."""

    def __init__(self) -> None:
        super().__init__()
        self.refuse = False
        self.prices = {
            price_id: price(price_id, CATALOGUE[plan][interval], interval)
            for (plan, interval), price_id in IDS.items()
        }

    def _get(self, path: str, params):
        self._call("get_price", path.rsplit("/", 1)[-1])
        if self.refuse:
            raise StripeRefused("Stripe answered 401 (fake)", status=401, code=None)
        found = self.prices.get(path.rsplit("/", 1)[-1])
        return json.loads(json.dumps(found)) if found else None


class Clock:
    def __init__(self) -> None:
        self.now = 1_000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def stripe(monkeypatch) -> PriceStripe:
    monkeypatch.setenv("SELECTA_STRIPE_PRICES", PRICES_JSON)
    return PriceStripe()


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def live(stripe, clock) -> LivePrices:
    return LivePrices(client=lambda: stripe, enabled=lambda: True, clock=clock, background=False)


@pytest.fixture(autouse=True)
def _a_clean_memory():
    yield
    live_prices.use(None)
    flags.use(None)


# Reading ------------------------------------------------------------------------------------


def test_the_prices_are_the_ones_stripe_has_now(live, stripe):
    stripe.prices["price_std_m"]["unit_amount"] = 799
    stripe.prices["price_pre_y"]["unit_amount"] = 11900

    found = live.current()

    assert found.source == "stripe" and found.reason is None
    assert found.pence("standard", "month") == 799
    assert found.pence("standard", "year") == 5900
    assert found.pence("premium", "month") == 1299
    assert found.pence("premium", "year") == 11900
    assert found.pence("free", "month") == 0 and found.pence("free", "year") == 0
    assert sorted(arg for _, arg in stripe.calls) == sorted(IDS.values())


def test_vat_is_only_claimed_when_every_price_says_inclusive(live, stripe):
    assert live.current().includes_vat is False  # every price says `unspecified`
    for found in stripe.prices.values():
        found["tax_behavior"] = "inclusive"
    live.invalidate()
    assert live.current().includes_vat is True
    stripe.prices["price_pre_y"]["tax_behavior"] = "exclusive"
    live.invalidate()
    assert live.current().includes_vat is False


def test_the_first_price_the_map_names_for_a_plan_is_the_one_checkout_uses(monkeypatch):
    doubled = {"price_new": {"plan": "standard", "interval": "month"},
               "price_old": {"plan": "standard", "interval": "month"}}
    monkeypatch.setenv("SELECTA_STRIPE_PRICES", json.dumps(doubled))
    assert live_prices.configured() == {("standard", "month"): "price_new"}


# Falling back -------------------------------------------------------------------------------


def _gone(stripe):
    del stripe.prices["price_std_y"]


def _archived(stripe):
    stripe.prices["price_pre_m"]["active"] = False


def _dollars(stripe):
    stripe.prices["price_std_m"]["currency"] = "usd"


def _wrong_interval(stripe):
    stripe.prices["price_std_y"]["recurring"]["interval"] = "month"


def _every_two_months(stripe):
    stripe.prices["price_std_m"]["recurring"]["interval_count"] = 2


def _tiered(stripe):
    stripe.prices["price_pre_y"]["unit_amount"] = None


def _refused(stripe):
    stripe.refuse = True


def _down(stripe):
    stripe.down = True


@pytest.mark.parametrize(("break_it", "reason", "named"), [
    (_gone, "missing", "Standard yearly (price_std_y)"),
    (_archived, "inactive", "Premium monthly (price_pre_m)"),
    (_dollars, "currency", "Standard monthly (price_std_m)"),
    (_wrong_interval, "interval", "Standard yearly (price_std_y)"),
    (_every_two_months, "interval", "Standard monthly (price_std_m)"),
    (_tiered, "amount", "Premium yearly (price_pre_y)"),
    (_refused, "stripe_refused", None),
    (_down, "stripe_unavailable", None),
])
def test_any_doubt_about_a_price_shows_the_built_in_ones(live, stripe, break_it, reason, named):
    break_it(stripe)

    found = live.current()

    assert found.source == "catalogue" and found.reason == reason and found.price == named
    assert found.amounts == CATALOGUE and found.includes_vat is False
    # what anyone may read says where the prices came from, and which catalogue (v2 or v3,
    # billing.plans_v3) they belong to, and nothing about why
    assert set(found.public()) == {
        "source", "currency", "prices_include_vat", "catalogue_version", "plans", "extras"
    }
    assert found.public()["extras"] == {}


@pytest.mark.parametrize(
    "setting", ["", "not json", "[]", json.dumps({"price_x": {"plan": "gold"}})]
)
def test_a_price_map_that_cannot_be_read_shows_the_built_in_ones(live, stripe, monkeypatch,
                                                                 setting):
    monkeypatch.setenv("SELECTA_STRIPE_PRICES", setting)
    found = live.current()
    assert (found.source, found.reason) == ("catalogue", "not_configured")
    assert stripe.calls == []


def test_a_map_without_a_yearly_price_shows_the_built_in_ones(live, stripe, monkeypatch):
    partial = {"price_std_m": {"plan": "standard", "interval": "month"}}
    monkeypatch.setenv("SELECTA_STRIPE_PRICES", json.dumps(partial))
    found = live.current()
    assert (found.source, found.reason, found.price) == ("catalogue", "price_map",
                                                         "Standard yearly")


def test_no_stripe_key_shows_the_built_in_ones(clock, monkeypatch):
    monkeypatch.setenv("SELECTA_STRIPE_PRICES", PRICES_JSON)
    monkeypatch.delenv("SELECTA_STRIPE_SECRET_KEY", raising=False)
    found = LivePrices(enabled=lambda: True, clock=clock, background=False).current()
    assert (found.source, found.reason) == ("catalogue", "not_configured")


def test_the_real_client_is_bounded_by_a_short_timeout(monkeypatch):
    monkeypatch.setenv("SELECTA_STRIPE_SECRET_KEY", "sk_test_not_a_real_key")
    client = live_prices._stripe_client()
    assert client._timeout == live_prices.STRIPE_TIMEOUT_SECONDS <= 5


def _set_up_script():
    """`setup_cloud.py` at the repository root, loaded by its path: it is not a package, so a
    plain import only worked when another test file had loaded it first, or when pytest was
    started as `python -m pytest` from the root."""
    import importlib.util
    import sys

    if "setup_cloud" not in sys.modules:
        spec = importlib.util.spec_from_file_location("setup_cloud", ROOT / "setup_cloud.py")
        assert spec and spec.loader
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
    return sys.modules["setup_cloud"]


def test_the_built_in_prices_are_the_ones_the_set_up_script_creates():
    setup_cloud = _set_up_script()

    for plan in ("standard", "premium"):
        assert dict(CATALOGUE[plan]) == setup_cloud.STRIPE_TEST_CATALOG[plan]["prices"]
    assert dict(CATALOGUE["free"]) == {"month": 0, "year": 0}
    # and the site's own fallback (web/src/cloud/prices.ts) holds the same four numbers
    site = (ROOT / "web/src/cloud/prices.ts").read_text("utf-8")
    for plan in ("standard", "premium"):
        month, year = CATALOGUE[plan]["month"], CATALOGUE[plan]["year"]
        assert re.search(rf"{plan}: plan\('{plan}', '\w+', {month}, {year}\)", site), plan


# The memory ---------------------------------------------------------------------------------


def test_stripe_is_asked_once_until_the_list_is_ten_minutes_old(live, stripe, clock):
    live.current()
    asked = len(stripe.calls)
    stripe.prices["price_std_m"]["unit_amount"] = 899

    clock.now += live_prices.TTL_SECONDS - 1
    assert live.current().pence("standard") == 699
    assert len(stripe.calls) == asked

    clock.now += 2
    assert live.current().pence("standard") == 899
    assert len(stripe.calls) == asked * 2


def test_a_failed_read_is_tried_again_after_a_minute_not_on_every_request(live, stripe, clock):
    stripe.prices["price_std_m"]["active"] = False
    assert live.current().reason == "inactive"
    asked = len(stripe.calls)
    stripe.prices["price_std_m"]["active"] = True

    assert live.current().reason == "inactive"
    assert len(stripe.calls) == asked

    clock.now += live_prices.RETRY_SECONDS + 1
    assert live.current().source == "stripe"


def test_a_short_outage_keeps_the_last_good_list(live, stripe, clock):
    stripe.prices["price_std_m"]["unit_amount"] = 799
    assert live.current().pence("standard") == 799

    stripe.down = True
    clock.now += live_prices.TTL_SECONDS + 1
    kept = live.current()
    assert kept.source == "stripe" and kept.pence("standard") == 799

    clock.now += live_prices.KEEP_SECONDS
    gone = live.current()
    assert (gone.source, gone.reason) == ("catalogue", "stripe_unavailable")


def test_an_archived_price_does_not_keep_the_last_good_list(live, stripe, clock):
    """Only Stripe being out of reach keeps the old list: an answer that says the price is
    archived is news, and the built-in price is shown with staff told why."""
    live.current()
    stripe.prices["price_std_m"]["active"] = False
    clock.now += live_prices.TTL_SECONDS + 1
    assert live.current().reason == "inactive"


def test_the_reason_is_logged_once_not_once_a_request(live, stripe, clock, caplog):
    stripe.prices["price_std_m"]["active"] = False
    with caplog.at_level(logging.INFO, logger="selecta.billing.live_prices"):
        for _ in range(4):
            live.current()
            clock.now += live_prices.RETRY_SECONDS + 1
        said = [record.getMessage() for record in caplog.records]
        assert len(said) == 1
        assert "Standard monthly (price_std_m) is archived in Stripe" in said[0]
        assert "Checkout would fail on it" in said[0]
        stripe.prices["price_std_m"]["active"] = True
        live.current()
        assert [record.getMessage() for record in caplog.records][1:] == [
            "Plan prices are read from Stripe."
        ]


def test_with_the_flag_off_stripe_is_never_asked(stripe, clock):
    off = LivePrices(client=lambda: stripe, enabled=lambda: False, clock=clock, background=False)
    found = off.current()
    assert (found.source, found.reason) == ("catalogue", "flag_off")
    assert found.amounts == CATALOGUE and stripe.calls == []


def test_the_build_flag_is_what_switches_it(stripe, monkeypatch):
    live_prices.use(LivePrices(client=lambda: stripe, background=False))
    flags.use("-billing.live_prices")
    assert live_prices.current().reason == "flag_off" and stripe.calls == []
    flags.use("")
    assert live_prices.current().source == "stripe"


# A read in the background -------------------------------------------------------------------


class SlowStripe(PriceStripe):
    """Answers only once the test lets it, so the time before the answer can be looked at."""

    def __init__(self) -> None:
        super().__init__()
        self.release = threading.Event()
        self.started = threading.Event()

    def _get(self, path: str, params):
        self.started.set()
        assert self.release.wait(5), "the test never released the fake Stripe"
        return super()._get(path, params)


def _settled(memory: LivePrices, seconds: float = 5.0) -> None:
    limit = time.monotonic() + seconds
    while memory._reading is not None and time.monotonic() < limit:
        time.sleep(0.01)
    assert memory._reading is None, "the background read did not finish"


def test_no_request_waits_on_stripe_and_only_one_read_runs(monkeypatch, clock):
    monkeypatch.setenv("SELECTA_STRIPE_PRICES", PRICES_JSON)
    slow = SlowStripe()
    memory = LivePrices(client=lambda: slow, enabled=lambda: True, clock=clock)
    try:
        started = time.monotonic()
        first = [memory.current() for _ in range(5)]
        assert time.monotonic() - started < 2
        assert {(found.source, found.reason) for found in first} == {("catalogue", "pending")}
        assert slow.started.wait(5)
        # a caller that may wait (the route, once) waits no longer than it said
        started = time.monotonic()
        assert memory.current(wait=0.05).reason == "pending"
        assert time.monotonic() - started < 2
    finally:
        slow.release.set()
    _settled(memory)
    assert memory.current().source == "stripe"
    assert len(slow.calls) == len(IDS)  # five requests, one read of the four prices


def test_a_stale_list_is_served_while_the_new_one_is_read(monkeypatch, clock):
    monkeypatch.setenv("SELECTA_STRIPE_PRICES", PRICES_JSON)
    slow = SlowStripe()
    slow.release.set()
    memory = LivePrices(client=lambda: slow, enabled=lambda: True, clock=clock)
    assert memory.current(wait=5).source == "stripe"
    _settled(memory)

    slow.release.clear()
    slow.prices["price_std_m"]["unit_amount"] = 899
    clock.now += live_prices.TTL_SECONDS + 1
    try:
        assert memory.current().pence("standard") == 699  # the old list, at once
    finally:
        slow.release.set()
    _settled(memory)
    assert memory.current().pence("standard") == 899


# The webhook --------------------------------------------------------------------------------


@pytest.mark.parametrize("kind", ["price.updated", "price.created", "price.deleted"])
def test_a_price_event_drops_the_list(stripe, clock, kind):
    memory = live_prices.use(
        LivePrices(client=lambda: stripe, enabled=lambda: True, clock=clock, background=False)
    )
    assert memory.current().pence("premium") == 1299
    stripe.prices["price_pre_m"]["unit_amount"] = 1499

    live_prices.on_stripe_event({"type": "customer.subscription.updated"})
    assert memory.current().pence("premium") == 1299

    live_prices.on_stripe_event({"type": kind})
    assert memory.current().pence("premium") == 1499


def test_a_read_that_started_before_the_price_changed_is_not_kept(monkeypatch, clock):
    monkeypatch.setenv("SELECTA_STRIPE_PRICES", PRICES_JSON)
    slow = SlowStripe()
    memory = LivePrices(client=lambda: slow, enabled=lambda: True, clock=clock)
    memory.current()
    assert slow.started.wait(5)
    reading = memory._reading
    memory.invalidate()
    slow.release.set()
    assert reading is not None and reading.wait(5)
    assert memory._kept is None  # the next read asks Stripe again


# The route ----------------------------------------------------------------------------------


@pytest.fixture
def client(cloud_engine, stripe, clock, monkeypatch):
    monkeypatch.setenv("SELECTA_STRIPE_WEBHOOK_SECRETS", WEBHOOK_SECRET)
    live_prices.use(
        LivePrices(client=lambda: stripe, enabled=lambda: True, clock=clock, background=False)
    )
    owner = SimpleNamespace(workspace=SimpleNamespace(id="w1"),
                            user=SimpleNamespace(id="u1", email="owner@example.com"),
                            can=lambda action: True)
    app = FastAPI()

    def current_claims(request: Request) -> Claims:
        raise AssertionError("the prices are read without signing in")

    billing_api.install_routes(
        app, engine=cloud_engine, allowed_origins=("https://app.test",),
        current_claims=current_claims, principal_for=lambda engine, claims, workspace_id: owner,
    )
    with TestClient(app) as test_client:
        yield test_client


def test_anyone_may_read_the_prices_and_they_carry_no_account_data(client, stripe):
    stripe.prices["price_std_m"]["unit_amount"] = 799
    for found in stripe.prices.values():
        found["tax_behavior"] = "inclusive"

    answer = client.get("/api/billing/prices")  # no Authorization, no workspace

    assert answer.status_code == 200
    assert answer.headers["cache-control"] == "public, max-age=60"
    assert answer.json() == {
        "source": "stripe",
        "currency": "gbp",
        "prices_include_vat": True,
        "catalogue_version": 2,
        "plans": [
            {"id": "free", "name": "Free", "month": 0, "year": 0},
            {"id": "standard", "name": "Standard", "month": 799, "year": 5900},
            {"id": "premium", "name": "Premium", "month": 1299, "year": 10900},
        ],
        "extras": {},
    }
    assert not re.search(r"w1|u1|owner@|price_|cus_|sub_", answer.text)


def test_the_route_answers_with_the_built_in_prices_when_stripe_cannot_be_read(client, stripe):
    stripe.down = True
    answer = client.get("/api/billing/prices").json()
    assert answer["source"] == "catalogue" and answer["prices_include_vat"] is False
    assert [(plan["month"], plan["year"]) for plan in answer["plans"]] == [
        (0, 0), (699, 5900), (1299, 10900)]
    assert "reason" not in answer


def test_a_signed_price_webhook_makes_the_next_read_ask_stripe_again(client, stripe):
    assert client.get("/api/billing/prices").json()["plans"][2]["month"] == 1299
    stripe.prices["price_pre_m"]["unit_amount"] = 1499
    assert client.get("/api/billing/prices").json()["plans"][2]["month"] == 1299

    raw = json.dumps(event("evt_price", "price.updated", {"id": "price_pre_m"})).encode()
    sent = client.post("/api/webhooks/stripe", content=raw,
                       headers={"Stripe-Signature": sign(raw, WEBHOOK_SECRET, int(time.time()))})

    assert sent.status_code == 200
    assert client.get("/api/billing/prices").json()["plans"][2]["month"] == 1499


def test_an_unsigned_price_webhook_drops_nothing(client, stripe):
    client.get("/api/billing/prices")
    stripe.prices["price_pre_m"]["unit_amount"] = 1499
    raw = json.dumps(event("evt_forged", "price.updated", {"id": "price_pre_m"})).encode()
    refused = client.post("/api/webhooks/stripe", content=raw,
                          headers={"Stripe-Signature": "t=1,v1=nope"})
    assert refused.status_code == 400
    assert client.get("/api/billing/prices").json()["plans"][2]["month"] == 1299


def test_the_route_belongs_to_the_flag_and_has_its_own_rate_limit():
    assert flags.route_owners()["GET /api/billing/prices"] == "billing.live_prices"
    flag = flags.registry()["billing.live_prices"]
    assert flag.core is None and flag.modes == ("cloud",)
    rule = ratelimit._strict("/api/billing/prices", "GET")
    assert rule is not None and rule.name == "billing_prices"
    assert ratelimit._strict("/api/billing/prices", "POST") is None
    assert not ratelimit.EXEMPT.match("/api/billing/prices")


def test_a_flood_of_price_reads_from_one_address_is_refused(stripe, clock):
    live_prices.use(
        LivePrices(client=lambda: stripe, enabled=lambda: True, clock=clock, background=False)
    )
    app = FastAPI()
    live_prices.install_routes(app)
    ratelimit.install(app, on=lambda: True, buckets=ratelimit.Buckets(clock=Clock()))
    rule = ratelimit._strict("/api/billing/prices", "GET")
    with TestClient(app) as test_client:
        answers = [test_client.get("/api/billing/prices").status_code
                   for _ in range(int(rule.burst) + 1)]
    assert answers == [200] * int(rule.burst) + [429]


# What staff are told ------------------------------------------------------------------------


def test_staff_hear_nothing_while_stripe_matches_the_built_in_prices(live):
    assert live_prices.drift_line(live.current()) is None
    assert live_prices.drift_line(live_prices.catalogue("flag_off")) is None
    assert live_prices.drift_line(live_prices.catalogue("pending")) is None


def test_staff_are_told_which_prices_differ(live, stripe):
    stripe.prices["price_std_m"]["unit_amount"] = 799
    stripe.prices["price_pre_y"]["unit_amount"] = 11900
    line = live_prices.drift_line(live.current())
    assert line == (
        "Stripe's prices differ from the built-in ones, and the site shows Stripe's: "
        "Standard monthly is GBP 7.99 in Stripe, GBP 6.99 built in; "
        "Premium yearly is GBP 119 in Stripe, GBP 109 built in. "
        "Update the built-in prices to match."
    )


@pytest.mark.parametrize(("break_it", "says"), [
    (_archived, "Premium monthly (price_pre_m) is archived in Stripe, so Checkout would fail"),
    (_gone, "Standard yearly (price_std_y) does not exist in this Stripe account or mode, so "
            "Checkout would fail"),
    (_dollars, "is not in GBP in Stripe, so Checkout would charge in a currency"),
    (_wrong_interval, "Checkout would bill at Stripe's interval"),
    (_down, "Stripe could not be reached"),
])
def test_staff_are_told_what_checkout_would_do_with_a_price_the_site_cannot_show(
        live, stripe, break_it, says):
    break_it(stripe)
    line = live_prices.drift_line(live.current())
    assert line.startswith("The site is showing the built-in plan prices, not Stripe's: ")
    assert says in line and "—" not in line


def test_money_is_written_as_lucy_and_staff_are_told_it():
    assert live_prices.money(699) == "GBP 6.99"
    assert live_prices.money(5900) == "GBP 59"
    assert live_prices.money(1205) == "GBP 12.05"


def test_the_customers_stripe_section_carries_the_line(live, stripe, monkeypatch):
    from selecta.admin import stripe_admin

    class Console:
        def get(self, path, params=None):
            return {"data": []}

    live_prices.use(live)
    monkeypatch.setattr(stripe_admin, "_account_resource",
                        lambda conn, actor, user_id, permission: SimpleNamespace(workspace_id="w1"))
    monkeypatch.setattr(stripe_admin, "client", lambda: Console())
    monkeypatch.setattr(stripe_admin, "_customer_ids", lambda conn, workspace_id: [])
    monkeypatch.setattr(stripe_admin, "_subscription_ids", lambda conn, workspace_id: set())

    assert stripe_admin.live(None, None, "u1")["price_note"] is None

    stripe.prices["price_pre_m"]["active"] = False
    live.invalidate()
    note = stripe_admin.live(None, None, "u1")["price_note"]
    assert "Premium monthly (price_pre_m) is archived in Stripe" in note
