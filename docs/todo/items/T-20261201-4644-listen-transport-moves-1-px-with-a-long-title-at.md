---
id: T-20261201-4644
title: Listen transport moves 1 px with a long title at 768px
area: shell
status: done
priority: high
who: claude
created: 2026-12-01
source: E2E shard 1 on PR 217, failing the same way since 2026-11-30
commit: 37d4c559
---

gp-polish.e2e.ts:97: at 768x1024 a long title moves Play and the seek bar down by 1 px. Good: Play and seek hold still whatever the title length. Measure in Edge.

2026-12-06: Settled by 37d4c559 (2026-12-01), which replaced Arial Black with the bundled Space Grotesk: gp-polish.e2e.ts:97 at 768x1024 passes on main run 47438333407 (job 145411874630, 2026-12-04). Measured in headless Edge at DPR 1 on this branch: short, long and medium titles all put Play at y 304.33. No code change.
