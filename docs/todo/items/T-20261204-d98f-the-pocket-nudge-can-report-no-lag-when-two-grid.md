---
id: T-20261204-d98f
title: The pocket nudge can report no lag when two grids sit 20 ms or more apart
area: library
status: open
priority: normal
who: owner
created: 2026-12-04
source: PR #231 (DJ craft) agent findings
commit:
---

The nudge searches only 20 ms, so grids further apart read as about 0 lag. Good: widen the search or flag the pair.

2026-12-06 (lane engines): Built behind `render.pocket_reach`, off, in both engines: the nudge searches 45 ms each way instead of 20, as the beat check and the low duck already do (render/engine.py `pocket_reach`, engine.ts `pocketLag`; the page sends the reach to the render worker and a clip made with it is named `web-render-1+pocket-reach-45ms`). Measured on the synthetic golden blends with B moved 0 to 40 ms: off, 25 and 30 ms gaps were nudged 5.6 and 10.3 ms, and 18 and 40 ms got none; on, every gap was found within 1.3 ms, and gaps inside 20 ms are nudged exactly as before. Tests: tests/test_pocket_reach.py, web/src/dsp/render/pocketReach.test.ts, renderWorker.test.ts. The owner's listen: turn `render.pocket_reach` on, then play the same three or four beatmatched blends of yours that flammed (kicks doubling, a "galloping" low end) through the overlap with it off and on, regenerating each seam; listen for the kicks landing as one hit with it on, and for no blend that sounded tight before now sounding loose. If it is as good or better, leave it on.
