---
id: T-20261130-fff2
title: Create the Lucy Boost and Marathon pack prices and set their sizes
area: billing
status: open
priority: normal
who: owner
created: 2026-11-30
source: PR #210 Phase 6; T-20261125-4771
commit:
---

Create Boost (GBP 3.99) and Marathon (GBP 9.99) one-off prices. Set SELECTA_STRIPE_PACK_PRICES with labels Boost and Marathon and their units (proposed 1,900,000 and 5,000,000, about 306 and 806 Plus turns, worst-case margin about 47% after VAT and fees; see usage.unit_economics.margin_table) and SELECTA_PACK_CONSENT_VERSION. Then switch billing.lucy_packs on.
