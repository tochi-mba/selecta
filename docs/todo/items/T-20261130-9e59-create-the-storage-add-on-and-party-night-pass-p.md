---
id: T-20261130-9e59
title: Create the storage add-on and Party Night Pass prices in Stripe
area: billing
status: open
priority: high
who: owner
created: 2026-11-30
source: PR #210 Phase 6
commit:
---

Create in Stripe: storage add-ons 100 GB (GBP 4.99 a month, 49 a year), 250 GB (9.99, 99), 500 GB (17.99, 179) as recurring prices, and the Party Night Pass at GBP 4.99 one-off. Set SELECTA_STRIPE_OFFER_PRICES, for example {"price_a": {"offer": "storage_100", "interval": "month"}, "price_p": {"offer": "party_pass"}}. Then switch billing.storage_addons and billing.party_pass on. The amounts must match src/selecta/billing/offers.py, which the page prints.
