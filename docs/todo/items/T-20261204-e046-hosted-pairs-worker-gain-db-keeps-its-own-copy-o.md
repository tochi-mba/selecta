---
id: T-20261204-e046
title: hosted_pairs.worker_gain_db keeps its own copy of the level rule
area: library
status: done
priority: later
who: claude
created: 2026-12-04
source: PR #231 (DJ craft) agent findings
commit: 5d9c6c10
---

Good: it calls analysis.song.level_db.

2026-12-06: worker_gain_db now calls analysis.song.level_db, the one rule, and keeps only its own None for a loudness that is unknown or not finite, so the pair plays live rather than at a guess. Done with the level rule work of T-20261204-c3e4; tests/test_level_rule.py holds level_db, hosted_render.gain_db and worker_gain_db to one table, and web/src/engine/level.test.ts holds the device to the same rows.
