"""Helpers that test_cloud_live_prices.py shares with other test files.

They moved here so no test file imports another (T-20261207-43cf).
"""

from __future__ import annotations

import json

from selecta.billing.live_prices import CATALOGUE
from selecta.billing.stripe_sync import StripeRefused
from support.cloud_billing_fakes import FakeStripe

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


