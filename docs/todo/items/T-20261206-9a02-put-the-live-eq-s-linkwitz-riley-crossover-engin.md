---
id: T-20261206-9a02
title: Put the live EQ's Linkwitz-Riley crossover (engine audit D17) behind a flag
area: devices
status: open
priority: normal
who: claude
created: 2026-12-06
source: to-do clear, lane engines, 2026-12-06
commit:
---

58c29d15 replaced the live seam EQ's bands with a Linkwitz-Riley crossover (web/src/dsp/seamMoves.ts, crossover-seam-moves-v2) and the phase match every rendered clip plays through (makePhaseMatch), with no SELECTA_FLAGS flag, so it cannot be turned off. Good: a flag, on by default since it shipped and measures within 0.0104 dB of the renders, whose off state plays the previous chain (seamMoves v1 and no phase match) and reflows cleanly; both states tested in seamMoves.test.ts. Split from T-20261204-ea0b.
