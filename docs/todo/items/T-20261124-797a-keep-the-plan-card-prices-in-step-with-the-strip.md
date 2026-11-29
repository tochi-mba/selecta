---
id: T-20261124-797a
title: Keep the plan card prices in step with the Stripe prices
area: billing
status: done
priority: normal
who: owner
created: 2026-11-24
source: docs/engineering/product-audit.md area D
commit: b02528c9
---

Billing.tsx shows fixed price strings (6.99 and 59, 12.99 and 109 pounds). If a Stripe price changes, these must change in the same release.

2026-11-29, settled in code: the plan cards no longer hold price strings. `web/src/cloud/Billing.tsx` reads them from `web/src/cloud/prices.ts`, the one place the landing page reads them from too, and `web/src/cloud/Billing.planCards.test.tsx` fails if those pence differ from `STRIPE_TEST_CATALOG` in `setup_cloud_catalog.py`, which is what `setup_cloud.py` creates in Stripe. What stays the owner's: a price changed by hand in the Stripe Dashboard is not seen by any test, so change a price by editing `STRIPE_TEST_CATALOG` and `prices.ts` together and creating the new Stripe price from them. Commits f07f2b40, 26e64bb4.

2026-11-29, superseded by live prices (flag `billing.live_prices`, docs/saas/08-billing.md section 8.9): the plan cards, the landing page and Lucy now read the prices Stripe has, so a change in Stripe is shown within 10 minutes and staff are told when Stripe differs from the built-in prices. The built-in prices are only the fallback; they are still held to `STRIPE_TEST_CATALOG` by tests.
