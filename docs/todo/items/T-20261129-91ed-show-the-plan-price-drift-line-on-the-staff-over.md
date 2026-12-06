---
id: T-20261129-91ed
title: Show the plan price drift line on the staff overview, not only in a customer
area: billing
status: done
priority: normal
who: claude
created: 2026-11-29
source: live prices build, 2026-11-29
commit: 1702a32f
---

The staff line about plan prices (admin/stripe_admin.py live, price_note) is shown inside one customer's Stripe section, because that is where the console shows Stripe today. Nobody sees it unless they open a customer. Good looks like: the same line (billing/live_prices.py drift_line) on the console's overview or status page, and an alert when it is not empty for more than an hour.

2026-12-06: The drift line (live_prices.drift_line) now leads the console overview (price_note, from memory, never waiting for Stripe), and the maintenance task price_drift (billing/price_drift.py, every 5 minutes, needs the Stripe key and SELECTA_STRIPE_PRICES) raises a billing.price_drift platform alert once the line has stood an hour, at most once a day. Both go with billing.live_prices. Final commit 1702a32f.
