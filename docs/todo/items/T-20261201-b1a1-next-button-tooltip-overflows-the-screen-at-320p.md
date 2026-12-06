---
id: T-20261201-b1a1
title: Next button tooltip overflows the screen at 320px
area: shell
status: done
priority: high
who: claude
created: 2026-12-01
source: E2E shard 1 on PR 217, failing the same way since 2026-11-30
commit: c27cd9de
---

layout-sweep-states.e2e.ts:56: at 320 px the Next button tooltip ends at 431 px; .tooltip uses left: 0 with nothing keeping it on screen. Good: tooltips flip or clamp to stay inside the viewport.

2026-12-06: keepTipInWindow in ui/controls.tsx places a tooltip on hover, focus and resize so all of it is inside the window, or under its control at the top. Measured in headless Edge at DPR 1 while playing: the Next tooltip runs 120 to 312 px at 320 (was 239 to 431). keepInWindow.test.ts passes; layout-sweep-states.e2e.ts:56 already passed on main run 47438333407 and is for CI.
