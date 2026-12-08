---
id: T-20261207-7053
title: Lucy's Library chip arrives late and pushes the page down 34px
area: library
status: open
priority: normal
who: claude
created: 2026-12-07
source: PR #239 CI, Edge E2E run at 05e5afc46, 2026-12-07
commit:
---

On /library the 'What needs tidying?' chip (web/src/lucy/hooks.ts library_tidy) renders after Lucy's state loads, so the search box and list move down about 34px once it appears. CI caught it twice: polish-p0033-library-skeleton-modes.e2e.ts (placeholder top 158px off, 'Search your library jumped up or down' by 34 at 320px) and s4-density.e2e.ts (words read before the chip arrived; that test now polls). Good: the chip's row keeps its space from the first paint (in the placeholder too), or the chip appears without moving what is below it, so P0033 passes whatever the load order.
