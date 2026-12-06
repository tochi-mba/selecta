"""The personal plan's billing emails (paying-customer audit gap 2): payment failed, plan ending
in three days, plan ended and "your plan is now", each due once, to a verified owner, with the
date in their own time zone. Nothing is sent for real: `RecordingSender` keeps them."""

from __future__ import annotations

import time

import pytest
from test_cloud_billing_fakes import PRICE_MAP, subscription

from selecta.billing.stripe_sync import (
    PAST_DUE_GRACE_SECONDS,
    recompute_snapshot,
    upsert_subscription,
)
from selecta.identity import accounts
from selecta.identity.schema import users
from selecta.identity.tokens import Claims
from selecta.notify import billing_mail, emails
from selecta.notify.mail import RecordingSender
from selecta.persistence import transaction

DAY = 86_400.0


@pytest.fixture
def owner(cloud_engine):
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


def test_a_new_paid_plan_says_so_once_without_amounts(cloud_engine, owner):
    now = time.time()
    store(cloud_engine, owner, subscription(workspace=owner, period_end=now + 30 * DAY), now)
    found = due(cloud_engine, now)
    assert set(found) == {"billing_plan_now"}
    assert "Standard" in found["billing_plan_now"].subject
    assert "£" not in found["billing_plan_now"].text  # the amount is Stripe's receipt


def test_a_failed_renewal_mails_the_grace_date_in_the_owners_time_zone(cloud_engine, owner):
    now = time.time()
    store(cloud_engine, owner, subscription(workspace=owner, period_end=now + 30 * DAY), now - DAY)
    store(cloud_engine, owner, subscription(workspace=owner, status="past_due",
                                            period_end=now + 30 * DAY), now)
    message = due(cloud_engine, now)["billing_payment_failed"]
    grace = billing_mail.day_in(now + PAST_DUE_GRACE_SECONDS, "Pacific/Auckland")
    assert grace in message.text
    assert "Update your card" in message.text


def test_a_cancelled_plan_warns_three_days_before_it_ends(cloud_engine, owner):
    now = time.time()
    ends = now + 10 * DAY
    store(cloud_engine, owner, subscription(workspace=owner, period_end=ends,
                                            cancel_at_period_end=True), now - 20 * DAY)
    assert "billing_plan_ending" not in due(cloud_engine, now)
    assert "billing_plan_ending" in due(cloud_engine, ends - 2 * DAY)


def test_the_drop_to_free_after_failed_payment_says_why_and_that_nothing_is_lost(
    cloud_engine, owner
):
    now = time.time()
    start = now - PAST_DUE_GRACE_SECONDS - DAY
    store(cloud_engine, owner, subscription(workspace=owner, status="past_due",
                                            period_end=now + 30 * DAY), start)
    store(cloud_engine, owner, subscription(workspace=owner, status="past_due",
                                            period_end=now + 30 * DAY), now)
    message = due(cloud_engine, now)["billing_plan_ended"]
    assert "because payment failed" in message.text
    assert "nothing has been deleted" in message.text


def test_each_email_goes_once_and_never_to_an_unverified_owner(cloud_engine, owner, monkeypatch):
    monkeypatch.setattr(emails, "enabled", lambda: True)
    monkeypatch.setattr(billing_mail, "on", lambda: True)
    now = time.time()
    store(cloud_engine, owner, subscription(workspace=owner, period_end=now + 30 * DAY), now)
    sender = RecordingSender()
    emails.run(cloud_engine, sender)
    emails.run(cloud_engine, sender)
    assert [message.kind for message in sender.sent] == ["billing_plan_now"]
    with transaction(cloud_engine) as conn:
        conn.execute(users.update().values(email_verified=False))
        assert billing_mail.due(conn, now) == []


def test_with_the_flag_off_nothing_is_due(cloud_engine, owner, monkeypatch):
    monkeypatch.setattr(emails, "enabled", lambda: True)
    monkeypatch.setattr(billing_mail, "on", lambda: False)
    now = time.time()
    store(cloud_engine, owner, subscription(workspace=owner, period_end=now + 30 * DAY), now)
    sender = RecordingSender()
    emails.run(cloud_engine, sender)
    assert sender.sent == []


def saved_export(engine, workspace, made, number=1):
    """A kept export, shaped as the export job writes one (tests/test_cloud_export_expiry.py)."""
    import hashlib

    from selecta.work.provenance import build
    from selecta.work.schema import artifacts

    export_id = f"export-{number}"
    digest = hashlib.sha256(export_id.encode()).hexdigest()
    with transaction(engine) as conn:
        conn.execute(artifacts.insert().values(
            id=export_id, workspace_id=workspace, kind="export", input_hash=digest,
            keys=[f"w/{workspace}/export/{digest}/attempts/{export_id}/mix.flac"],
            checksum="c" * 64, size_bytes=10,
            provenance=build({"songs": ["a" * 64]}, {"export": 1}),
            created_at=made, last_used_at=made))


def test_the_drop_to_free_names_saved_mix_files_and_when_they_go(cloud_engine, owner):
    """T-20261129-b076: exports are removed once Free's 7 days run from the drop."""
    from selecta import flags

    now = time.time()
    store(cloud_engine, owner, subscription(workspace=owner, period_end=now + 30 * DAY),
          now - 40 * DAY)
    saved_export(cloud_engine, owner, now - 20 * DAY)
    saved_export(cloud_engine, owner, now - 2 * DAY, number=2)
    store(cloud_engine, owner, subscription(workspace=owner, status="canceled",
                                            period_end=now - 1), now)
    message = due(cloud_engine, now)["billing_plan_ended"]
    gone = billing_mail.day_in(now + 7 * DAY, "Pacific/Auckland")
    assert f"the 2 mix files you made in the cloud studio will be removed on {gone}" in message.text
    assert "Apart from the mix files below, anything over Free's limits" in message.text
    flags.use("-cloud.export_expiry")
    try:
        quiet = due(cloud_engine, now)["billing_plan_ended"]
    finally:
        flags.use(None)
    assert "mix file" not in quiet.text and "Anything over Free's limits" in quiet.text


def test_an_account_with_no_saved_exports_gets_no_such_line(cloud_engine, owner):
    now = time.time()
    store(cloud_engine, owner, subscription(workspace=owner, period_end=now + 30 * DAY),
          now - 40 * DAY)
    store(cloud_engine, owner, subscription(workspace=owner, status="canceled",
                                            period_end=now - 1), now)
    message = due(cloud_engine, now)["billing_plan_ended"]
    assert "mix file" not in message.text and "Anything over Free's limits" in message.text
