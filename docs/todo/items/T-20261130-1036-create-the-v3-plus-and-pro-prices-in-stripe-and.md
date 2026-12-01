---
id: T-20261130-1036
title: Create the v3 Plus and Pro prices in Stripe and turn billing.plans_v3 on
area: billing
status: open
priority: high
who: owner
created: 2026-11-30
source: PR #210 Phase 6
commit:
---

Create in Stripe (test, then live): Plus GBP 7.99 a month and GBP 69 a year, Pro GBP 14.99 a month and GBP 129 a year, all tax inclusive. Add each to SELECTA_STRIPE_PRICES with "version": 3 (plan ids stay standard and premium). Then switch billing.plans_v3 on. Until both, every account stays on v2 and Checkout never offers a v3 price (offers.checkout_price).
