---
id: T-20261130-f0dc
title: Read add-on, pass and pack amounts live from Stripe
area: billing
status: doing
priority: normal
who: claude
created: 2026-11-30
source: PR #210 Phase 6
commit:
---

billing.live_prices reads the plan prices from Stripe; the add-on, pass and pack amounts on Plan and billing are the built-in ones in billing/offers.py and web/src/cloud/prices.ts. Read them live too and add them to the staff drift line, so a price changed in Stripe can never be shown at the old amount.
