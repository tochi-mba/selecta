---
id: T-20261126-f825
title: Turn on monthly renewal reminders, and decide on a pause option, in Stripe
area: billing
status: open
priority: high
who: owner
created: 2026-11-26
source: docs/research/worth-paying-for.md
commit:
---

Researched and built on 2026-11-29; `docs/saas/08-billing.md` sections 8.6 and 8.8 have the detail. What is left is the owner's, in the Stripe Dashboard. Do each step in test mode first, then in live mode.

**What was found**

- Renewal reminder emails are a Dashboard switch only. Stripe has no API setting for them and documents no choice of monthly or yearly: one switch covers every plan that is charged automatically. Source: https://docs.stripe.com/billing/revenue-recovery/customer-emails
- Pausing can come from Stripe's own customer portal, so no pause feature of our own is needed. Stripe added it to the portal API on 2026-10-28. SelectaDJ's portal set-up now turns it on (1, 2 or 3 months), the app says "your plan is paused" with a button to start it again, the owner gets a "paused" email instead of "your plan has ended", and a second checkout is refused while a plan is paused (flag `billing.pause`). Sources: https://docs.stripe.com/customer-management/pause-subscriptions and https://docs.stripe.com/changelog/endive/2026-10-28/customer-portal-subscription-pausing

**Step 1: renewal reminders (about 2 minutes)**

1. Open https://dashboard.stripe.com/settings/billing/automatic (Settings, Billing, Subscriptions and emails).
2. Find the section "Email notifications and customer management".
3. Turn on "Send emails about upcoming renewals".
4. In the section "Prevent failed payments", find "Upcoming renewal events" and choose 7 days. That is how long before a renewal the email goes.
5. Save.
6. While on that page, check the switches `docs/saas/08-billing.md` section 8.6 lists: failed-payment emails and cancelled-subscription emails must be off, so nobody gets two emails for one event.

One decision: with this on, a monthly member gets a reminder before every monthly renewal. That is more often than the UK rules are expected to ask (the 2024 proposals said before the 6th payment and every 6 after; the final timing was still unconfirmed in October 2026). If one email a month feels like too much, leave the switch off and say so: Claude then builds SelectaDJ's own reminder at the legal cadence.

**Step 2: the portal with pausing (about 5 minutes, after this pull request is deployed)**

1. Run the portal set-up (the same step as T-20261124-2568). Staging: `python setup_cloud.py --provision-stripe-portal-test`. Production: `selecta billing-portal-setup` with the live key, then set `SELECTA_STRIPE_PORTAL_CONFIGURATION` on the API to the id it prints.
2. Read what it prints. "Customers can pause a plan for 1, 2, 3 month(s) instead of cancelling." means Stripe accepted the pause. "Stripe refused the setting for pause" means the Stripe account's API version is older than 2026-10-28: open https://dashboard.stripe.com/workbench/overview, find "API versions", press Upgrade, and run the set-up again.
3. See it as a customer. In test mode open https://dashboard.stripe.com/test/customers, pick a customer with an active subscription, press the "..." menu and, under Actions, "Open customer portal". The subscription should offer Pause beside Cancel.
4. If Pause is not offered: open that subscription in the Dashboard and look for "Billing mode". Pause needs Flexible. If it says Classic, press "Update subscription", scroll to "Advanced settings", set Billing mode to Flexible and save (new subscriptions are Flexible by default once the account's API version is 2025-09-30 or later). Stripe also only shows Pause in its redesigned customer portal: if https://dashboard.stripe.com/settings/billing/portal has no "Pause" section, the account does not have the redesigned portal yet, and Stripe support can say when it will.
5. Pause the test subscription for 1 month in the portal, then open Plan & billing in SelectaDJ staging. Until the paid period ends nothing changes. Once the pause starts it should say "Your ... plan has been paused since ..." with a "Start it again" button and no plan picker. A Stripe test clock moves time forward for this.

To offer other lengths, set `SELECTA_STRIPE_PORTAL_PAUSE_MONTHS` (for example `1,3,6`) before running the set-up; `off` offers no pause. To switch pausing off everywhere, turn the `billing.pause` flag off and run the set-up again.

Not verified: the build may not call Stripe, so none of this has run against a Stripe account. Step 2 is the first real run; tell Claude what it prints if anything differs.

Not built, filed separately: the app says a pause only once it has started. Showing "your plan pauses on ..." before the period ends is T-20261129-3f80.

**2026-11-29, step 1 done (Claude in the owner's browser, at the owner's request):** in live mode, "Send emails about upcoming renewals" is now on and saved; "Upcoming renewal events" was already 7 days. The emails for failed card payments, failed bank debits, expiring cards and trial endings were already off. The sandbox hides these switches, so there is no test-mode copy to set. Left as found: "Include a link for customers to manage their subscriptions" is off, and the payment-update link is "a mix of both (Legacy)" pointing at www.selectadj.app. Step 2 still waits for this pull request to be deployed.
