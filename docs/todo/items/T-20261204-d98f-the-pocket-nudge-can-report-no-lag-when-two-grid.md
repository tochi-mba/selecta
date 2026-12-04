---
id: T-20261204-d98f
title: The pocket nudge can report no lag when two grids sit 20 ms or more apart
area: library
status: open
priority: normal
who: claude
created: 2026-12-04
source: PR #231 (DJ craft) agent findings
commit:
---

The nudge searches only 20 ms, so grids further apart read as about 0 lag. Good: widen the search or flag the pair.
