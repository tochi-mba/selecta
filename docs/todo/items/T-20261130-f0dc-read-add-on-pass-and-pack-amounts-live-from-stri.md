---
id: T-20261130-f0dc
title: Read add-on, pass and pack amounts live from Stripe
area: billing
status: done
priority: normal
who: claude
created: 2026-11-30
source: PR #210 Phase 6
commit: 1702a32f
---

billing.live_prices reads the plan prices from Stripe; the add-on, pass and pack amounts on Plan and billing are the built-in ones in billing/offers.py and web/src/cloud/prices.ts. Read them live too and add them to the staff drift line, so a price changed in Stripe can never be shown at the old amount.

2026-12-06: The storage add-on, Party Night Pass and Lucy pack amounts are read from Stripe in the same pass as the plan prices, through the existing Stripe client and the configured price ids (SELECTA_STRIPE_OFFER_PRICES, SELECTA_STRIPE_PACK_PRICES); each is checked like a plan price and falls back to the repo's number when unset or failing, named in the drift line. /api/billing/prices carries extras; Plan & billing, the welcome plans and the pack shop use them. Final commit 1702a32f.
