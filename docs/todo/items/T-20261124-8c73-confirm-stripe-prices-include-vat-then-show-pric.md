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

2026-11-29, what the code does now (flag `billing.live_prices`, docs/saas/08-billing.md section 8.9): the site reads each Stripe price's `tax_behavior` and shows "Prices include VAT." on the landing page strip and the plan cards only when Stripe reports `inclusive` on all four prices. Until then it says nothing about VAT. So this item is no longer "confirm, then ask for the line": making the four prices inclusive in Stripe makes the line appear by itself within 10 minutes.

What Stripe's documentation says (docs.stripe.com/tax/products-prices-tax-codes-tax-behavior and the Update a price API reference, read 2026-11-29): a price's `tax_behavior` is `inclusive`, `exclusive` or `unspecified`. A price that says `unspecified` can be set to `inclusive` or `exclusive` once. After it is set to either, it can never be changed. The account's default tax behaviour (Tax settings, "Include tax in prices": Automatic, Inclusive or Exclusive) applies to every price that still says `unspecified`; Automatic means inclusive for GBP. The code cannot read that account default, which is why an `unspecified` price never shows the VAT line even where the default already makes it inclusive.

What the owner does for the prices that already exist:
1. Staging (test mode): run `python setup_cloud.py --provision-stripe-test`. It now creates new test prices as inclusive, and sets inclusive on an existing test price that still says unspecified. It prints one line per price. A test price that says exclusive cannot be changed: archive it in Stripe and run the command again.
2. Production (live mode): in the Stripe Dashboard open each of the four prices named in `SELECTA_STRIPE_PRICES` (Standard monthly and yearly, Premium monthly and yearly) and look at "Include tax in price".
   - It says unspecified (or follows the default): edit the price and choose "Yes" (inclusive). This cannot be undone, and inclusive is what UK consumer prices need.
   - It says inclusive: nothing to do.
   - It says exclusive: VAT is being added on top of the price shown. It cannot be changed. Create a new price for the same amount and interval with tax included, put its id in `SELECTA_STRIPE_PRICES` in place of the old one, restart the API, then archive the old price. Existing subscribers stay on the old price until moved.
3. Check: open the landing page signed out. The plans strip says "Prices include VAT." If it does not after 10 minutes, open any customer in the staff console: the Stripe section says in one line which price could not be shown and why.

This has not been run against the real Stripe account. Close this item once step 3 shows the line in production.
