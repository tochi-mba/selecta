---
id: T-20261125-2d6b
title: Register SelectaDJ with MetaBrainz at the right tier before web cover lookups go live
area: legal
status: open
priority: high
who: owner
created: 2026-11-25
source: Feel analysis, 2026-11-25 (ADR-0477, ADR-0478)
commit:
---

ADR-0478 uses MusicBrainz data. MetaBrainz asks companies with revenue or expected revenue to join a supporter tier: free while the product is not publicly offered, 100 to 599 dollars a month (Bronze) once it is public. What to do: sign up at metabrainz.org/supporters/account-type and tell Claude which tier, so the licence register can record it. The flag library.art_lookup stays off for customers until then.

2026-12-06: Triage 2026-12-06: library.art_lookup is already on by default since 2026-12-01 (e858e3cd), but nothing records a MetaBrainz sign-up or tier. The flag's own text says the free tier only applies while the product is not publicly offered.

2026-12-06: Correction, triage 2026-12-06: the remark about the free tier applying only while the product is not publicly offered is from this item's own text, not from the flag.
