---
id: T-20261126-012b
title: Put the VAT-inclusive price on the landing page
area: branding
status: blocked
priority: high
who: claude
created: 2026-11-26
source: docs/research/worth-paying-for.md
commit:
---

Welcome.tsx shows no price by design. NN/g found that hiding prices makes people hostile, and UK drip-pricing rules (DMCC Act, in force since April 2025) want headline prices to include VAT. Good looks like: a short plans strip on the landing page with Free, Standard and Premium, VAT-inclusive, the yearly total beside the monthly price, and a small per-day figure beside, never instead of, the monthly price (about 23p a day for Standard). Blocked until the owner confirms the Stripe prices include VAT (T-20261124-8c73).

2026-11-29, the plans strip is built without any VAT claim (flag `cloud.welcome_prices`, on by default): Free, Standard and Premium from `web/src/cloud/prices.ts`, the monthly price as the figure, the yearly total beside it, a small per-day figure beside it, one line on what each plan is for, and "Every plan, Free included, gets the transitions."

Still blocked on T-20261124-8c73, because the code does not make the prices VAT-inclusive. What was found: `setup_cloud.py` creates the four Stripe prices with product, currency, unit_amount, interval, nickname, lookup_key and metadata, and sets no `tax_behavior`. Checkout turns Stripe automatic tax on (`src/selecta/billing/webhooks.py`, `lucy_packs_routes.py`). So whether GBP 6.99 already includes VAT, or VAT is added on top at checkout, is decided by the Stripe account's own tax settings (its default tax behaviour), which only the owner can see. Until the owner confirms it there, the landing page shows the prices and says nothing about VAT. To finish: once 8c73 is confirmed, add the line "Prices include VAT" under the strip in `web/src/cloud/welcome/sections.tsx` (PlansStrip) and its test, then mark this done.
