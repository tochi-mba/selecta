---
id: T-20261129-3f80
title: Say an upcoming pause on Plan & billing before it starts
area: billing
status: doing
priority: later
who: claude
created: 2026-11-29
source: docs/saas/08-billing.md section 8.8, T-20261126-f825
commit:
---

A member who pauses a plan in the Stripe portal keeps the plan until the paid period ends, and only then does SelectaDJ say it is paused (billing.standing state paused). Between choosing the pause and the period end, the app says nothing: only Stripe's portal shows the date. Good looks like: Plan & billing says 'Your plan pauses on {date} and starts again on {date}', with a button to the portal to remove the pause. The dates live on the subscription schedule the portal creates (a pause schedule), not on the subscription, so this needs the schedule fetched when the subscription has one (billing/stripe_sync.py upsert, billing/standing.py) and the subscription_schedule.created, updated and released webhook events added to STRIPE_REQUIRED_WEBHOOK_EVENTS in setup_cloud_catalog.py and to the webhook's accepted types. Check the schedule's field names against Stripe's API reference and a test-mode pause before building; they were not verified when this was filed.
