---
id: T-20261206-f66a
title: A song move in a 120-song Edit takes 0.7 to 2.3 s to paint on a slowed CPU during a render
area: editor
status: open
priority: high
who: claude
created: 2026-12-06
source: to-do clear, lane ci, 2026-12-06
commit:
---

web/e2e/t0265-constrained-profiles.e2e.ts 'a 120-song Edit on a slowed CPU during a render' fails its 500 ms budget: 658 ms in PR #238's Edge CI and 2294 ms here on 2026-12-06 (the 64-cell Studio case beside it passes). The spec is right: a keyboard move (ArrowUp on a grip) must paint inside 500 ms on the constrained profile (T0265). Good looks like: a profile of one move (what re-renders across 120 rows, and what the running render's polling adds), a fix, and the case passing locally and in CI. Related: T-20261206-5a3e (key presses waiting on paint on Listen and Discover) and MI-0162-02, where Stage's keydown on Pause took 277 to 336 ms.
