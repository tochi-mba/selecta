---
id: T-20261201-d19a
title: Listen transport jumps 21 px when Spectrum is turned off
area: shell
status: open
priority: high
who: claude
created: 2026-12-01
source: E2E shard 1 on PR 217, failing the same way since 2026-11-30
commit:
---

gp-polish.e2e.ts:136: turning off Spectrum moves Play up 21 px. The hero visualizer and its tools are absolutely positioned, so the shift comes from elsewhere. Good: the transport stays fixed when display panels change.
