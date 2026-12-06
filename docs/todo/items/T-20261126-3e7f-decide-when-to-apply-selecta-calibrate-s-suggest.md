---
id: T-20261126-3e7f
title: Decide when to apply selecta calibrate's suggestions (planner.calibrated_gates)
area: local-app
status: open
priority: normal
who: owner
created: 2026-11-26
source: docs/engineering/calibration.md
commit:
---

2026-12-06: 2026-12-06 (lane planner): selecta calibrate on a copy of the owner's home (2026-12-06): 178 rated seams read (rated 6 to 10 Nov), all from before records kept the pair's facts, 44 of them last-resort cuts. Tempo gap, beat grid, key distance, cut tempo and level step: 0 rated seams to fit on (not enough ratings to say). Shortest blend: 59 rated seams; at today's 8 bars 46 liked and 9 disliked let through, 2 and 2 held back (balanced accuracy 0.57); at 9 bars 0.59; verdict keep. Nothing would move, so planner.calibrated_gates stays off. Re-run selecta calibrate once records carry the pair's facts (every seam made since late November does) and there are rated ones to fit on; the calibration now reaches every Desktop planner (T-20261126-3138), so applying one would change set planning, reels and seams alike.
