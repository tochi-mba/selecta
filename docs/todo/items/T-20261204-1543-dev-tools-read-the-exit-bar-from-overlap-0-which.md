---
id: T-20261204-1543
title: Dev tools read the exit bar from overlap[0], which vocals out moved
area: library
status: done
priority: normal
who: claude
created: 2026-12-04
source: PR #231 (DJ craft) agent findings
commit: f6eaa672
---

reel and cli read overlap[0]; for acapella_out it is now where the voice-alone stretch starts. Good: they read the cut.

2026-12-06: planner_core.heard.heard_seam reads the cut a move records (vocals out's is where B lands on A's exit cue), else where the overlap starts; the reel's seam and word-take exit bar, selecta mix and the seam preview (seams.py preview_seam) read it. Tests: tests/test_reel.py, three new.
