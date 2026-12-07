"""Pausing a plan instead of cancelling it (docs/saas/08-billing.md section 8.8, flag
`billing.pause`, T-20261126-f825).

The pause is Stripe's own, offered in the customer portal SelectaDJ configures. What is ours:
the portal configuration that offers it, saying a paused plan in the app and by email, and never
letting a pause become a second subscription. Nothing here calls Stripe."""

# ruff: noqa: F811 -- imported pytest fixtures are intentionally requested by test arguments.

from __future__ import annotations

import time

import pytest
from test_cloud_billing_api import checkout, client, stripe  # noqa: F401
from test_cloud_billing_emails import due, owner  # noqa: F401
from test_cloud_billing_emails import store as store_for
from test_cloud_billing_fakes import PRICE_MAP, subscription

from selecta import flags
from selecta.billing import branding, standing
from selecta.billing.stripe_sync import (
    StripeRefused,
    effective_entitlement,
    recompute_snapshot,
    upsert_subscription,
)
from selecta.persistence import transaction

NOW = 1_800_000_000.0
DAY = 86_400.0
END = NOW + 20 * DAY
PRODUCTS = {"prod_standard": ["price_standard_month", "price_standard_year"]}
PAUSE = "features[subscription_pause]"
DOWNGRADE = "features[subscription_update][schedule_at_period_end]"


def paused(**extra):
    """The subscription as Stripe sends it once a pause has started."""
    details = {"paused": {"type": "subscription", "transitioned_at": END,
                          "subscription": {"type": "pause_requested"}}}
    return subscription(status="paused", period_end=END, status_details=details, **extra)


def store(engine, sub, now=NOW):
    with transaction(engine) as conn:
        upsert_subscription(conn, "w1", sub, now, price_map=PRICE_MAP)
        recompute_snapshot(conn, "w1", PRICE_MAP, now)


def told(engine, now=NOW):
    with transaction(engine) as conn:
        return standing.describe(conn, "w1", effective_entitlement(conn, "w1", now), now)


# The portal configuration ------------------------------------------------------------------


def test_the_portal_offers_a_pause_of_one_two_or_three_months_by_default():
    data = branding.portal_configuration(PRODUCTS, {})
    assert data[f"{PAUSE}[enabled]"] == "true"
    assert data[f"{PAUSE}[duration][type]"] == "interval_options"
    options = {key: value for key, value in data.items() if "[interval_options]" in key}
    assert options == {
        f"{PAUSE}[duration][interval_options][0][interval]": "month",
        f"{PAUSE}[duration][interval_options][0][interval_count]": "1",
        f"{PAUSE}[duration][interval_options][1][interval]": "month",
        f"{PAUSE}[duration][interval_options][1][interval_count]": "2",
        f"{PAUSE}[duration][interval_options][2][interval]": "month",
        f"{PAUSE}[duration][interval_options][2][interval_count]": "3",
    }
    # cancelling stays exactly as easy: the pause is offered beside it, never instead of it
    assert data["features[subscription_cancel][enabled]"] == "true"
    assert data["features[subscription_cancel][mode]"] == "at_period_end"


def test_the_operator_chooses_the_lengths_or_turns_pausing_off():
    assert branding.pause_months({branding.PAUSE_MONTHS_ENV: "6, 1,1"}) == (1, 6)
    for off in ("off", "OFF", "none", "0"):
        assert branding.pause_months({branding.PAUSE_MONTHS_ENV: off}) == ()
    data = branding.portal_configuration(PRODUCTS, {branding.PAUSE_MONTHS_ENV: "off"})
    # said as off, so running set-up again takes the pause away from a portal that had it
    assert data[f"{PAUSE}[enabled]"] == "false"
    assert not any("[duration]" in key for key in data)


@pytest.mark.parametrize("value", ["two", "1.5", "0,1", "37", "1,2,3,4,5,6", "1;2"])
def test_a_length_stripe_would_refuse_is_refused_first_in_plain_words(value):
    with pytest.raises(ValueError, match="SELECTA_STRIPE_PORTAL_PAUSE_MONTHS"):
        branding.pause_months({branding.PAUSE_MONTHS_ENV: value})


def test_with_the_flag_off_the_portal_is_set_up_without_a_pause():
    with flags.bound({"billing.pause": False}):
        assert branding.pause_months({}) == ()
        data = branding.portal_configuration(PRODUCTS, {branding.PAUSE_MONTHS_ENV: "1,2"})
    assert data[f"{PAUSE}[enabled]"] == "false"


def test_a_downgrade_waits_for_the_period_end_as_plan_and_billing_says():
    data = branding.portal_configuration(PRODUCTS, {})
    assert data[f"{DOWNGRADE}[conditions][0][type]"] == "decreasing_item_amount"
    assert data[f"{DOWNGRADE}[conditions][1][type]"] == "shortening_interval"
    # an upgrade still starts at once and is prorated
    assert data["features[subscription_update][proration_behavior]"] == "create_prorations"
    # with no prices to switch between there is no plan switching to schedule
    assert not any(key.startswith(DOWNGRADE) for key in branding.portal_configuration({}, {}))


class FakePortal:
    """Stripe's two portal calls. `refuses` names key prefixes this account does not know."""

    def __init__(self, refuses=(), status=400, existing=True):
        self.refuses, self.status, self.existing = tuple(refuses), status, existing
        self.posts: list[tuple[str, dict[str, str], str]] = []

    def _get(self, path, params):
        if path.startswith("/v1/prices/"):
            return {"product": {"id": "prod_1"}}
        mine = {"id": "bpc_ours", "metadata": {"selectadj": branding.PORTAL_MARK}}
        return {"data": [{"id": "bpc_other", "metadata": {}}] + ([mine] if self.existing else [])}

    def _post(self, path, data, key):
        self.posts.append((path, dict(data), key))
        if any(name.startswith(prefix) for name in data for prefix in self.refuses):
            raise StripeRefused("Stripe answered 400.", status=self.status, code="unknown")
        return {"id": "bpc_new"}


def test_set_up_says_what_the_portal_now_offers():
    fake = FakePortal(existing=False)
    done = branding.set_up_portal_report(fake, ["price_1", "price_2"], {})
    assert (done.id, done.created, done.pause_months, done.left_out) == (
        "bpc_new", True, (1, 2, 3), ())
    assert len(fake.posts) == 1 and fake.posts[0][0] == "/v1/billing_portal/configurations"
    words = branding.setup_words(done)
    assert words[0] == ("Created bpc_new. Set SELECTA_STRIPE_PORTAL_CONFIGURATION=bpc_new "
                        "on the API.")
    assert words[1] == "Customers can pause a plan for 1, 2, 3 month(s) instead of cancelling."
    assert len(words) == 2


def test_when_stripe_does_not_know_the_pause_the_portal_is_set_up_without_it_and_says_so():
    fake = FakePortal(refuses=[PAUSE])
    done = branding.set_up_portal_report(fake, ["price_1"], {})
    assert (done.id, done.created, done.pause_months, done.left_out) == (
        "bpc_ours", False, (), ("pause",))
    first, second = fake.posts
    assert first[0] == second[0] == "/v1/billing_portal/configurations/bpc_ours"
    assert not any(key.startswith(PAUSE) for key in second[1])
    # everything else is still sent, and each attempt has its own idempotency key
    assert second[1][f"{DOWNGRADE}[conditions][0][type]"] == "decreasing_item_amount"
    assert second[1]["features[subscription_cancel][mode]"] == "at_period_end"
    assert first[2] != second[2]
    said = " ".join(branding.setup_words(done))
    assert "Stripe refused the setting for pause" in said
    assert "Customers can pause" not in said and "is not offered" not in said


def test_an_older_account_still_gets_a_portal_that_cancels_at_the_period_end():
    fake = FakePortal(refuses=[PAUSE, DOWNGRADE])
    done = branding.set_up_portal_report(fake, ["price_1"], {})
    assert done.left_out == ("pause", "downgrades at the period end")
    assert len(fake.posts) == 3
    sent = fake.posts[-1][1]
    assert sent["features[subscription_cancel][mode]"] == "at_period_end"
    assert sent["features[subscription_update][enabled]"] == "true"
    assert len(branding.setup_words(done)) == 3


def test_a_refusal_about_something_else_is_raised_not_hidden():
    wrong_key = FakePortal(refuses=["features"], status=401)
    with pytest.raises(StripeRefused):
        branding.set_up_portal_report(wrong_key, ["price_1"], {})
    assert len(wrong_key.posts) == 1  # nothing is retried for a refusal that is not about a setting
    always = FakePortal(refuses=["business_profile"])
    with pytest.raises(StripeRefused):
        branding.set_up_portal_report(always, ["price_1"], {})
    assert len(always.posts) == 3


def test_the_old_two_value_answer_still_works():
    assert branding.set_up_portal(FakePortal(), ["price_1"], {}) == ("bpc_ours", False)


def test_set_up_with_pausing_off_says_it_is_not_offered():
    done = branding.set_up_portal_report(FakePortal(), ["price_1"],
                                         {branding.PAUSE_MONTHS_ENV: "off"})
    assert done.pause_months == () and done.left_out == ()
    assert "Pausing a plan is not offered" in branding.setup_words(done)[1]


# What the app says -------------------------------------------------------------------------


def test_a_paused_plan_is_free_and_the_account_is_told_it_is_paused_not_ended(cloud_engine):
    store(cloud_engine, subscription(period_end=END))
    assert told(cloud_engine) is None  # a pause that has not started yet changes nothing
    store(cloud_engine, paused(), now=END + 60)
    with transaction(cloud_engine) as conn:
        assert effective_entitlement(conn, "w1", END + 60).plan_id == "free"
    found = told(cloud_engine, END + 60)
    assert (found["state"], found["plan_label"], found["at"]) == ("paused", "Standard", round(END))
    # months into the pause it is still said: a pause has no thirty-day notice window
    assert told(cloud_engine, END + 80 * DAY)["state"] == "paused"


def test_when_stripe_resumes_it_the_plan_is_back_and_nothing_is_said(cloud_engine):
    store(cloud_engine, subscription(period_end=END))
    store(cloud_engine, paused(), now=END + 60)
    back = END + 30 * DAY
    store(cloud_engine, subscription(period_end=back + 30 * DAY), now=back)
    with transaction(cloud_engine) as conn:
        assert effective_entitlement(conn, "w1", back).plan_id == "standard"
    assert told(cloud_engine, back) is None


def test_with_the_flag_off_a_paused_plan_says_nothing_as_before(cloud_engine):
    store(cloud_engine, subscription(period_end=END))
    store(cloud_engine, paused(), now=END + 60)
    with flags.bound({"billing.pause": False}):
        assert told(cloud_engine, END + 60) is None


def test_a_pause_without_stripes_date_is_still_said(cloud_engine):
    store(cloud_engine, subscription(period_end=END))
    store(cloud_engine, subscription(status="paused", period_end=END), now=END + 60)
    found = told(cloud_engine, END + 60)
    assert (found["state"], found["at"]) == ("paused", None)
    assert standing.paused_since({"status_details": {"paused": None}}) is None


def test_a_paused_plan_mails_that_it_is_paused_instead_of_ended(cloud_engine, owner):
    now = time.time()
    active = subscription(workspace=owner, period_end=now - 60)
    store_for(cloud_engine, owner, active, now - 30 * DAY)
    store_for(cloud_engine, owner, {**active, "status": "paused"}, now)
    found = due(cloud_engine, now)
    assert set(found) == {"billing_plan_paused"}
    message = found["billing_plan_paused"]
    assert message.subject == "Your SelectaDJ Standard plan is paused"
    assert "won't renew while it is paused" in message.text
    assert "nothing has been deleted" in message.text
    assert "ended" not in message.text and "£" not in message.text
    with flags.bound({"billing.pause": False}):
        assert set(due(cloud_engine, now)) == {"billing_plan_ended"}


# Never a second subscription ---------------------------------------------------------------


def test_checkout_is_refused_while_the_workspace_has_a_paused_plan(client, stripe, cloud_engine):
    store(cloud_engine, subscription(period_end=END), now=time.time() - 40 * DAY)
    store(cloud_engine, paused(), now=time.time())

    refused = checkout(client)

    assert refused.status_code == 409
    assert refused.json()["detail"] == {"code": "subscription_paused"}
    assert stripe.posts == []  # no customer and no Checkout were made for it


def test_checkout_opens_again_once_the_paused_plan_is_cancelled(client, stripe, cloud_engine):
    store(cloud_engine, paused(), now=time.time() - DAY)
    store(cloud_engine, subscription(status="canceled", period_end=END), now=time.time())
    assert checkout(client).status_code == 200


# A pause chosen but not started (T-20261129-3f80) ------------------------------------------


def with_pause(pause_at, resume_at=None, state="scheduled", as_object=False):
    """The subscription with its schedule expanded, as the portal leaves it after a pause is
    chosen (Stripe's "Pause and resume subscriptions" guide): the dates are Unix seconds."""
    entry = {"key": "ps_1", "pause": {"pause_at": pause_at, "status": {"type": state}}}
    if resume_at is not None:
        entry["resume"] = {"resume_at": {"timestamp": resume_at} if as_object else resume_at,
                           "status": {"type": "scheduled"}}
    schedule = {"id": "sub_sched_1", "object": "subscription_schedule", "status": "active",
                "subscription": "sub_1", "pause_schedules": [entry]}
    return subscription(period_end=END, schedule=schedule)


def test_a_pause_chosen_in_the_portal_is_said_before_it_starts(cloud_engine):
    store(cloud_engine, with_pause(END, END + 30 * DAY))
    found = told(cloud_engine)
    assert (found["state"], found["plan_label"], found["at"], found["resumes_at"]) == (
        "pausing", "Standard", round(END), round(END + 30 * DAY))
    with transaction(cloud_engine) as conn:
        assert effective_entitlement(conn, "w1", NOW).plan_id == "standard"  # nothing changes yet
    # a date given as {"timestamp": ...}, or a pause with no date to start again, is read too
    store(cloud_engine, with_pause(END, END + 30 * DAY, as_object=True))
    assert told(cloud_engine)["resumes_at"] == round(END + 30 * DAY)
    store(cloud_engine, with_pause(END))
    assert told(cloud_engine)["resumes_at"] is None


def test_a_removed_started_or_failed_pause_is_not_said_as_coming(cloud_engine):
    store(cloud_engine, with_pause(END, END + 30 * DAY, state="error"))
    assert told(cloud_engine) is None
    store(cloud_engine, subscription(period_end=END, schedule="sub_sched_1"))  # not expanded
    assert told(cloud_engine) is None
    store(cloud_engine, with_pause(END, END + 30 * DAY))
    assert told(cloud_engine, END + 1) is None  # its date has passed
    with flags.bound({"billing.pause": False}):
        assert told(cloud_engine) is None


def test_the_schedule_events_fetch_the_subscription_again():
    from selecta.billing.webhooks import HANDLED_TYPES, event_refs

    assert {"subscription_schedule.created", "subscription_schedule.updated",
            "subscription_schedule.released"} <= HANDLED_TYPES
    made = {"data": {"object": {"object": "subscription_schedule", "id": "sub_sched_1",
                                "subscription": "sub_1", "customer": "cus_1"}}}
    assert event_refs(made) == {"object": "subscription_schedule", "subscription": "sub_1",
                                "customer": "cus_1"}
    released = {"data": {"object": {"object": "subscription_schedule", "id": "sub_sched_1",
                                    "subscription": None, "released_subscription": "sub_1"}}}
    assert event_refs(released)["subscription"] == "sub_1"
