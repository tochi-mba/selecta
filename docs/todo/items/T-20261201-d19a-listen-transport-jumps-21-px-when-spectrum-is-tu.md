---
id: T-20261201-d19a
title: Listen transport jumps 21 px when Spectrum is turned off
area: shell
status: done
priority: high
who: claude
created: 2026-12-01
source: E2E shard 1 on PR 217, failing the same way since 2026-11-30
commit: 13224a28
---

gp-polish.e2e.ts:136: turning off Spectrum moves Play up 21 px. The hero visualizer and its tools are absolutely positioned, so the shift comes from elsewhere. Good: the transport stays fixed when display panels change.

2026-12-06: Not a layout shift: Playwright scrolls the window to reach the Spectrum toggle, which sits below the fold at 1440x900 since 554cb5b9 (Why this transition open for the first blends) and 928d777d (Ask Lucy row) made the side column taller. Measured in headless Edge: Play stays at page y 338.06 through every toggle while the window scrolls. gp-polish.e2e.ts geometry() now measures on the page; for CI.
