---
id: T-20261201-dbaf
title: Library rows shift 6px while off-screen rows draw
area: library
status: done
priority: high
who: claude
created: 2026-12-01
source: E2E shard 1 on PR 217, failing the same way since 2026-11-30
commit: b21e0a0f
---

library-row-estimate.e2e.ts:115 (three variants): rows on screen move 6 px as off-screen rows are drawn, over the 4 px limit. Good: the row height estimate keeps on-screen rows within 4 px.

2026-12-06: Cards were drawn 21 to 23 px shorter than their estimates at every width and density; the six card figures in operations.css now match the cards as drawn in Edge, and e2e/library-row-estimate.e2e.ts passes 6 of 6 locally (the shift cases included).
