"""Helpers that test_bz_billing_routes.py shares with other test files.

They moved here so no test file imports another (T-20261207-43cf).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import sqlalchemy as sa

from selecta.business.commercial_facts import (
    MemberFacts,
    OrgFacts,
    VenueFacts,
)
from selecta.business.commercial_schema import biz_subscriptions
from selecta.persistence import transaction

ORG = "ws-org-1"


DAY = 86_400


@dataclass
class _Workspace:
    id: str
    kind: str = "business"


@dataclass
class _User:
    id: str = "user-owner"


@dataclass
class _Principal:
    workspace: _Workspace
    workspace_role: str
    user: _User = field(default_factory=_User)


@dataclass
class FakeStripe:
    calls: list[tuple[str, dict]] = field(default_factory=list)
    tax_status: str = "valid"
    charges: dict[str, dict] = field(default_factory=dict)
    period_end: float | None = None

    def _log(self, name: str, **kwargs: Any) -> dict:
        self.calls.append((name, kwargs))
        return {"id": f"{name}_1"}

    def get_subscription(self, subscription_id: str) -> dict:
        return {"id": subscription_id, "customer": "cus_1", "currency": "gbp",
                "status": "active", "items": {"data": []},
                "current_period_end": self.period_end}

    def preview_upcoming_invoice(self, **kwargs: Any) -> dict:
        self.calls.append(("preview", kwargs))
        prorated = kwargs["proration_behavior"] == "create_prorations"
        lines = [{"amount": 1200, "proration": True}] if prorated else []
        return {"subtotal": 10000, "discount": 0, "tax": 2000, "total": 12000,
                "lines": {"data": lines}}

    def update_customer(self, customer_id: str, **kwargs: Any) -> dict:
        return self._log("update_customer", customer_id=customer_id, **kwargs)

    def list_invoices(self, *, customer: str, status: str | None = None) -> list[dict]:
        return [{"id": "in_draft", "status": "draft"}, {"id": "in_paid", "status": "paid"}]

    def update_invoice(self, invoice_id: str, **kwargs: Any) -> dict:
        return self._log("update_invoice", invoice_id=invoice_id, **kwargs)

    def update_subscription(self, subscription_id: str, **kwargs: Any) -> dict:
        return self._log("update_subscription", subscription_id=subscription_id, **kwargs)

    def add_subscription_item(self, subscription_id: str, **kwargs: Any) -> dict:
        return {**self._log("add_item", subscription_id=subscription_id, **kwargs),
                "price": kwargs["price"]}

    def update_subscription_item(self, item_id: str, **kwargs: Any) -> dict:
        return self._log("update_item", item_id=item_id, **kwargs)

    def verify_tax_id(self, *, country: str, value: str) -> dict:
        return {"status": self.tax_status, "reference": "vies-1"}

    def create_balance_credit(self, customer: str, **kwargs: Any) -> dict:
        return self._log("credit", customer=customer, **kwargs)

    def get_charge(self, charge_id: str) -> dict | None:
        return self.charges.get(charge_id)

    def refund_charge(self, charge_id: str, **kwargs: Any) -> dict:
        return self._log("refund", charge_id=charge_id, **kwargs)


def make_org(venues: int = 2, names: tuple[str, ...] = ()) -> OrgFacts:
    vs = tuple(
        VenueFacts(f"v{i}", names[i] if i < len(names) else f"Venue {i}", zones=2)
        for i in range(venues)
    )
    members = (MemberFacts("user-owner", "owner"), MemberFacts("user-staff", "staff"))
    return OrgFacts(ORG, ORG, "Acme Bars", vs, members)


def subscribe(engine, now: float, **extra: Any) -> None:
    values = {
        "id": "sub-row", "workspace_id": ORG, "organisation_id": ORG,
        "stripe_customer_id": "cus_1", "stripe_subscription_id": "sub_1", "currency": "GBP",
        "interval": "month", "status": "active", "quantities": {}, "raw": {},
        "created_at": now, "updated_at": now,
    }
    values.update(extra)
    with transaction(engine) as conn:
        conn.execute(sa.insert(biz_subscriptions).values(**values))
