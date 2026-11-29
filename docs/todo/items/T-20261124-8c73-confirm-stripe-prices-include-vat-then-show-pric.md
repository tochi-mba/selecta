---
id: T-20261124-8c73
title: Confirm Stripe prices include VAT, then show Prices include VAT
area: billing
status: open
priority: high
who: owner
created: 2026-11-24
source: docs/saas/CHANGES-2026-11.md item 3
commit:
---

2026-11-29, what the code shows (from the landing page build, PR #172): `setup_cloud.py` creates the Standard and Premium prices with no `tax_behavior`, and Checkout has Stripe automatic tax on. So the code alone does not make the prices VAT-inclusive: it depends on the Stripe account. To confirm, the owner opens the Stripe Dashboard tax settings and checks that the default tax behaviour is "inclusive" (tax is included in the price), or opens each of the four prices and checks it says tax is included. If it is exclusive or unset, VAT would be added on top of GBP 6.99 and GBP 12.99 at checkout, which the UK drip-pricing rule does not allow for a headline price. Once confirmed, "Prices include VAT" can go on the plan cards and on the landing page strip (T-20261126-012b).
