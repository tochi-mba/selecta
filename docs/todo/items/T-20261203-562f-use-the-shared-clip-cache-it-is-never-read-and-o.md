---
id: T-20261203-562f
title: Use the shared clip cache: it is never read, and on a hit it returns zero dry sides
area: storage
status: open
priority: normal
who: claude
created: 2026-12-03
source: docs/research/engine-audit-2026-12.md (DJ craft programme, 2026-12-03), finding C15
commit:
---

The shared clip cache is built but unused. On a hit, src/selecta/seam_cache.py around line 336 returns zero dry sides, which are the dry A and B sides the audit needs. Good: seam jobs read the shared cache, a hit returns the real dry sides (or the audit is skipped on purpose and says so), and a test covers a hit.
