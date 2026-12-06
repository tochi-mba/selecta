---
id: T-20261129-91ed
title: Show the plan price drift line on the staff overview, not only in a customer
area: billing
status: doing
priority: normal
who: claude
created: 2026-11-29
source: live prices build, 2026-11-29
commit:
---

The staff line about plan prices (admin/stripe_admin.py live, price_note) is shown inside one customer's Stripe section, because that is where the console shows Stripe today. Nobody sees it unless they open a customer. Good looks like: the same line (billing/live_prices.py drift_line) on the console's overview or status page, and an alert when it is not empty for more than an hour.
