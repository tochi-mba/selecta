"""Helpers that test_cloud_billing_emails.py shares with other test files.

They moved here so no test file imports another (T-20261207-43cf).
"""

from __future__ import annotations

import time

import pytest

from selecta.billing.stripe_sync import (
    recompute_snapshot,
    upsert_subscription,
)
from selecta.identity import accounts
from selecta.identity.tokens import Claims
from selecta.notify import billing_mail
from selecta.persistence import transaction
from support.cloud_billing_fakes import PRICE_MAP


@pytest.fixture(name="owner")
def fixture_owner(cloud_engine):
    now = time.time()
    claims = Claims(subject="user_billing", issued_at=now, expires_at=now + 3600,
                    email="owner@example.com", email_verified=True)
    with transaction(cloud_engine) as conn:
        principal = accounts.provision(
            conn, claims, age_confirmed=True, timezone="Pacific/Auckland"
        )
    return principal.workspace.id


def store(engine, workspace, sub, now):
    with transaction(engine) as conn:
        upsert_subscription(conn, workspace, sub, now, price_map=PRICE_MAP)
        recompute_snapshot(conn, workspace, PRICE_MAP, now)


def due(engine, now):
    with transaction(engine) as conn:
        return {message.kind: message for message in billing_mail.due(conn, now)}
