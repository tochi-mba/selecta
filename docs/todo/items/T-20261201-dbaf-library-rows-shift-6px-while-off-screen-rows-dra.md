---
id: T-20261201-dbaf
title: Library rows shift 6px while off-screen rows draw
area: library
status: open
priority: high
who: claude
created: 2026-12-01
source: E2E shard 1 on PR 217, failing the same way since 2026-11-30
commit:
---

library-row-estimate.e2e.ts:115 (three variants): rows on screen move 6 px as off-screen rows are drawn, over the 4 px limit. Good: the row height estimate keeps on-screen rows within 4 px.
