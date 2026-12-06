---
id: T-20261204-c3e4
title: No golden covers source windows over 60 s, and level_db differs at minus infinite loudness
area: library
status: done
priority: later
who: claude
created: 2026-12-04
source: PR #231 (DJ craft) agent findings
commit: 5d9c6c10
---

Python clamps to a finite gain, the browser returns 0. Good: one rule and a long-source golden.

2026-12-06: One level rule in level_db, hosted_render.gain_db and worker_gain_db (0 where loudness or peak is not finite), the same table in both engines' tests; long-blend-126 added and generated in c544d44a.
