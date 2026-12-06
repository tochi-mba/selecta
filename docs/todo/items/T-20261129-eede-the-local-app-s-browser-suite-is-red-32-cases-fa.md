---
id: T-20261129-eede
title: The local app's browser suite is red: 40 cases fail across the two Edge E2E shards
area: ci
status: done
priority: now
who: claude
created: 2026-11-29
source: CI green lane, 2026-11-29 (fix/ci-green), run 46317882970 job 141521720848
commit: 8ad21276
---

The browser jobs only start when the web job is green, and it had been red, so nobody saw these. On fix/ci-green (commit eb11244b) the web job is green and Edge E2E shard 1 of 2 finished with 309 passed and 32 failed in 45 minutes; shard 2 of 2 (job 141521720839) ran 58.7 minutes with 285 passed and 8 failed, then was cut off at its 60 minute limit: s3-0051-gallery-matrix.e2e.ts (2), polish-p0022-state-themes.e2e.ts (2), t0251-request-race.e2e.ts (1), s3-0073-baseline-and-memory.e2e.ts (1), p0136-responsiveness.e2e.ts (1), mp-0294-export-and-study.e2e.ts (1), mp-0289-stem-studio.e2e.ts (1). verify needs both shards, and each failing case is tried twice, which is what pushes a shard past its limit. Shard 1 by file follows. By file: listen.e2e.ts (8), fp-first-paint.e2e.ts (6), lx-library.e2e.ts (4), library-row-estimate.e2e.ts (3), fp-theme-boundaries.e2e.ts (2), gp-polish.e2e.ts (2), mp-0279-component-gallery.e2e.ts (2), mi-0162-performance.e2e.ts (1), micro-polish-geometry.e2e.ts (1), mp-0276-surface-depth.e2e.ts (1), mp-0278-css-ownership.e2e.ts (1), mp-0284-listen.e2e.ts (1). What the log says for the two largest: listen.e2e.ts looks for one h1.display and now finds two (the playing title and a second, aria-hidden title beside it), so every case stops on a strict mode violation; fp-first-paint.e2e.ts expects nothing inside #root at first paint and finds one element ("the app did not run"). Others: a Library row on screen moves 6 px as off-screen rows are drawn at 320 px, a lime that is not a main action on /workshop, the gallery finds two buttons named Primary, and the Studio grid's p95 frame is over budget. None of this was looked into: each needs deciding whether the page or the test is wrong. The failed job's log has every error; the job keeps traces as the artifact browser-test-results-1. Good: both Edge E2E shards green.

2026-12-06: 2026-12-06, lane ui: the remainder, the gallery's second Primary and Save, came from the motion gallery's three levels; each level now names its specimens with a visually hidden level word (Primary at Still) and polish-components.test.tsx checks each looked-up name is drawn once. The rest of main's red browser suite, 68 cases on run 47438333407 (2026-12-04), several in files named here, is carried by T-20261206-7749.
