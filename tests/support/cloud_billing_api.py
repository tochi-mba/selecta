"""Helpers that test_cloud_billing_api.py shares with other test files.

They moved here so no test file imports another (T-20261207-43cf).
"""

from __future__ import annotations

import json
import time
from types import SimpleNamespace

import pytest
import sqlalchemy as sa
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from selecta.billing import api as billing_api
from selecta.billing.schema import stripe_customers
from selecta.identity.tokens import Claims
from selecta.persistence import transaction
from support.cloud_billing_fakes import (
    PRICES_JSON,
    WEBHOOK_SECRET,
    FakeStripe,
    sign,
)

ORIGIN = "https://app.test"


CONSENT = "uk-terms-2026-11"


ACCEPTED = {
    "plan": "standard", "interval": "month", "consent_version": CONSENT,
    "accepted_terms": True, "requested_immediate_access": True,
    "acknowledged_cancellation_right": True,
}


class BillingStripe(FakeStripe):
    """FakeStripe plus the session calls the routes make."""

    def __init__(self) -> None:
        super().__init__()
        self.posts: list[tuple[str, dict]] = []
        self.made_with: list[tuple[str, str | None]] = []

    def __call__(self, key: str, api_version: str | None = None) -> BillingStripe:
        self.made_with.append((key, api_version))
        return self

    def create_customer(self, **fields):
        self._call("create_customer", fields["workspace_id"])
        self.posts.append(("customer", fields))
        return {"id": "cus_new", "object": "customer"}

    def create_checkout_session(self, **fields):
        self._call("create_checkout_session", fields["price_id"])
        self.posts.append(("checkout", fields))
        return {"id": "cs_new", "url": "https://checkout.stripe.com/c/pay/cs_new"}

    def create_portal_session(self, **fields):
        self._call("create_portal_session", fields["customer_id"])
        self.posts.append(("portal", fields))
        return {"id": "bps_new", "url": "https://billing.stripe.com/p/session/bps_new"}


@pytest.fixture(name="stripe")
def fixture_stripe(monkeypatch) -> BillingStripe:
    fake = BillingStripe()
    monkeypatch.setattr(billing_api, "HttpStripeClient", fake)
    monkeypatch.setenv("SELECTA_STRIPE_SECRET_KEY", "sk_test_routes")
    monkeypatch.setenv("SELECTA_STRIPE_API_VERSION", "2026-10-01")
    monkeypatch.setenv("SELECTA_STRIPE_PRICES", PRICES_JSON)
    monkeypatch.setenv("SELECTA_STRIPE_WEBHOOK_SECRETS", f" whsec_old , {WEBHOOK_SECRET} ,")
    monkeypatch.setenv("SELECTA_CHECKOUT_CONSENT_VERSION", CONSENT)
    monkeypatch.setenv("SELECTA_IP_HASH_KEY", "pepper")
    return fake


@pytest.fixture(name="client")
def fixture_client(cloud_engine):
    owner = SimpleNamespace(workspace=SimpleNamespace(id="w1"),
                            user=SimpleNamespace(id="u1", email="owner@example.com"),
                            can=lambda action: True)
    app = FastAPI()

    def current_claims(request: Request) -> Claims:
        return Claims(subject="auth0|owner", issued_at=1, expires_at=2, email="owner@example.com",
                      email_verified=True)

    billing_api.install_routes(
        app, engine=cloud_engine, allowed_origins=(ORIGIN,), current_claims=current_claims,
        principal_for=lambda engine, claims, workspace_id: owner,
    )
    with TestClient(app) as test_client:
        yield test_client


def checkout(client, body=None, key="retry-1"):
    sent = {"Origin": ORIGIN, "Idempotency-Key": key}
    return client.post("/api/billing/checkout", json=body or ACCEPTED, headers=sent)


def rows(engine, table):
    with transaction(engine) as conn:
        return [dict(row) for row in conn.execute(sa.select(table)).mappings()]


def with_customer(engine):
    with transaction(engine) as conn:
        conn.execute(sa.insert(stripe_customers).values(
            workspace_id="w1", stripe_customer_id="cus_w1", created_at=1.0))


def portal(client, body=None, origin=ORIGIN):
    headers = {"Idempotency-Key": "portal-1"}
    if origin:
        headers["Origin"] = origin
    return client.post("/api/billing/portal", json=body or {}, headers=headers)


def post_event(client, evt, *, secret=WEBHOOK_SECRET, now=None):
    raw = json.dumps(evt).encode()
    timestamp = int(now if now is not None else time.time())
    return client.post("/api/webhooks/stripe", content=raw,
                       headers={"Stripe-Signature": sign(raw, secret, timestamp)})
