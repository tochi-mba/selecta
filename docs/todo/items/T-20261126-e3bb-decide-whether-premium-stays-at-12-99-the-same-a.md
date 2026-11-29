---
id: T-20261126-e3bb
title: Decide whether Premium stays at £12.99, the same as Spotify Premium in the UK
area: billing
status: done
priority: high
who: owner
created: 2026-11-26
source: docs/research/worth-paying-for.md
commit: b02528c9
---

Spotify Premium is £12.99 a month in the UK since November 2025, exactly SelectaDJ Premium's price, so visitors will compare a DJ for their own files with all the music in the world. Options: keep £12.99 and say plainly what it replaces (a hired DJ for one night, a request app, planning a set by hand) and anchor it against the party budget rather than other apps; or price Premium under £10. Pricing too low also signals a toy (price as a quality signal). The owner decides; ideally after the willingness-to-pay talks in the beta item.

2026-11-26, the owner decided: Premium stays at £12.99 a month. The copy justifies it against the party budget and says what it replaces (a hired DJ for one night, a request app, planning a set by hand), never against other apps and never with a made-up "was" price.

2026-11-29, built (flag `billing.price_anchor`): Premium's card says "It takes the place of a hired DJ for the night, a request app and a set planned by hand, for less than a round of drinks a month." It shows only where the card sells Rooms, since a request app is one of the three. A small per-day figure sits beside each monthly price ("about 23p a day", "about 43p a day": twelve payments over 365 days), never instead of it, and not beside the yearly price. No other app is named and no old price is shown; a test holds both. "Less than a round of drinks" is the one claim that cannot be checked in code: it rests on a round for three costing more than £12.99 at ordinary UK pub prices. If the owner would rather not say it, change `PREMIUM_ANCHOR` in `web/src/cloud/Billing.tsx` and the flag's `words` in `src/selecta/flags/cloud.json` together. The price itself is held to the Stripe catalogue by a test (`setup_cloud_catalog.py` against `web/src/cloud/prices.ts`). Commits f07f2b40, 16d2a016, 26e64bb4.
