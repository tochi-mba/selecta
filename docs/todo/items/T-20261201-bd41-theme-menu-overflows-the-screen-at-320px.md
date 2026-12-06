---
id: T-20261201-bd41
title: Theme menu overflows the screen at 320px
area: shell
status: done
priority: high
who: claude
created: 2026-12-01
source: E2E shard 1 on PR 217, failing the same way since 2026-11-30
commit: c27cd9de
---

layout-sweep-states.e2e.ts:48: at 320 px the theme menu ends at 333 px, off screen. Good: every bar menu stays inside the viewport at 320 px.

2026-12-06: keepMenuInWindow in ui/controls.tsx moves a menu along only as far as keeps it inside the window (the old flip to left 0 ran the theme list from 143 to 333 px at 320). Measured in headless Edge at DPR 1: the theme list sits at 8 to 198 px at 320 and 300 px. keepInWindow.test.ts passes; layout-sweep-states.e2e.ts:48 is for CI.
