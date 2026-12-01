---
id: T-20261201-4644
title: Listen transport moves 1 px with a long title at 768px
area: shell
status: open
priority: high
who: claude
created: 2026-12-01
source: E2E shard 1 on PR 217, failing the same way since 2026-11-30
commit:
---

gp-polish.e2e.ts:97: at 768x1024 a long title moves Play and the seek bar down by 1 px. Good: Play and seek hold still whatever the title length. Measure in Edge.
