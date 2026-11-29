---
id: T-20261129-4db8
title: Subscribe the Stripe webhook to price events
area: billing
status: open
priority: normal
who: owner
created: 2026-11-29
source: docs/saas/08-billing.md 8.9
commit:
---

The API drops its cached plan prices when a verified price.created, price.updated or price.deleted webhook arrives (src/selecta/billing/live_prices.py on_stripe_event). Stripe only sends those if the webhook endpoint is subscribed to them. Good looks like: in the Stripe Dashboard, Developers, Webhooks, open the SelectaDJ endpoint (test and live), add the three price events, and save. Without this nothing breaks: a price change is picked up within 10 minutes instead of at once. They are not in STRIPE_REQUIRED_WEBHOOK_EVENTS because adding them there would fail set-up checks on endpoints that work today.
