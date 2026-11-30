---
id: T-20261130-50a8
title: Local Lucy seeds no names from the page context
area: local-app
status: open
priority: later
who: claude
created: 2026-11-30
source: PR #210 phase 4
commit:
---

The local turn route takes the typed page context and uses its expected revision, but local Lucy seeds no names from it (Cloud seeds $playing, $nextSeam, $selected, $selectedSeam, $taste). Good looks like: local Lucy's runtime is seeded from the local library and queue the same way, every id checked against the library.
