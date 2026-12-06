---
id: T-20261126-3138
title: Calibrated gates reach only the Desktop seam planner; set planning, reels, word rules and stem gates keep the hand-set values
area: local-app
status: done
priority: normal
who: claude
created: 2026-11-26
source: docs/engineering/calibration.md
commit: 272ad969
---

2026-12-06: Done. enumerate_candidates applies fit.gates_in_use() where its caller names no gates, and selecta.calibration names desktop_gates as that source, so the set planner, the reels and the seam chooser all apply an applied calibration with planner.calibrated_gates on; the word rules, roll limits and stem gates have no value the fit moves. Evidence for the flag: selecta calibrate on a copy of the owner's home (2026-12-06): 178 rated seams read (rated 6 to 10 Nov), all from before records kept the pair's facts, 44 of them last-resort cuts. Tempo gap, beat grid, key distance, cut tempo and level step: 0 rated seams to fit on (not enough ratings to say). Shortest blend: 59 rated seams; at today's 8 bars 46 liked and 9 disliked let through, 2 and 2 held back (balanced accuracy 0.57); at 9 bars 0.59; verdict keep. Nothing would move, so planner.calibrated_gates stays off.
