---
id: T-20261201-bd41
title: Theme menu overflows the screen at 320px
area: shell
status: open
priority: high
who: claude
created: 2026-12-01
source: E2E shard 1 on PR 217, failing the same way since 2026-11-30
commit:
---

layout-sweep-states.e2e.ts:48: at 320 px the theme menu ends at 333 px, off screen. Good: every bar menu stays inside the viewport at 320 px.
