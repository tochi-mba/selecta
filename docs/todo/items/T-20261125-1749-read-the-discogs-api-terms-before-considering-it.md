---
id: T-20261125-1749
title: Read the Discogs API terms before considering it as an art or details source
area: legal
status: done
priority: later
who: claude
created: 2026-11-25
source: Feel analysis, 2026-11-25 (ADR-0477, ADR-0478)
commit: 7e388cbb
---

The Discogs API terms page would not load on 2026-11-25, so Discogs is left out of ADR-0478. Good: the terms are read, and the source table in ADR-0478 and the licence register say what they allow.

2026-12-06: Discogs' API Terms of Use and developer pages answer 403 to automated reading (and an archive copy was not used), so the facts come from a search summary: terms last updated 27 May 2025; commercial use generally allowed unless Discogs decides otherwise; some data CC0, some 'restricted data'; images defined separately. ADR-0478's table now says this and that Discogs stays unused. No licence register row: no Discogs data or code is used. If Discogs is ever wanted, a person must read the full terms first. Final commit 7e388cbb.
