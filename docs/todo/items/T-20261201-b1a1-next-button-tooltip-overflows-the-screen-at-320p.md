---
id: T-20261201-b1a1
title: Next button tooltip overflows the screen at 320px
area: shell
status: open
priority: high
who: claude
created: 2026-12-01
source: E2E shard 1 on PR 217, failing the same way since 2026-11-30
commit:
---

layout-sweep-states.e2e.ts:56: at 320 px the Next button tooltip ends at 431 px; .tooltip uses left: 0 with nothing keeping it on screen. Good: tooltips flip or clamp to stay inside the viewport.
