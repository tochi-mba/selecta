---
id: T-20261206-fd46
title: Add the three subscription schedule events to the Stripe webhook endpoints, then pause once in test mode
area: billing
status: open
priority: normal
who: owner
created: 2026-12-06
source: to-do clear, lane admin, 2026-12-06
commit:
---

T-20261129-3f80 (073e10f8) reads a pause chosen in the portal from the subscription schedule and handles subscription_schedule.created, subscription_schedule.updated and subscription_schedule.released. Both Stripe webhook endpoints (test for staging, live for production) need those three events added in the Stripe dashboard (Developers, Webhooks, the endpoint, Select events); python setup_cloud.py --audit-stripe-webhook names them until they are. Then, in test mode with a test clock: pause an eligible subscription in the portal, check Plan & billing says 'pauses on ... and starts again on ...', press Remove the pause and check the notice goes. Good looks like: the audit passes and the staging walk-through matches.
