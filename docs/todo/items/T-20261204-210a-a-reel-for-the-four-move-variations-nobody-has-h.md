---
id: T-20261204-210a
title: A reel for the four move variations nobody has heard yet
area: library
status: open
priority: normal
who: either
created: 2026-12-04
source: PR #234, reel move-variations-1
commit:
---

Reel move-variations-1 (2026-12-04) turned ten vary.* flags on: every clip was rated good. Four stay off because no clip played a varied version of them: vary.bass_swap_blend (both bass swap picks chose the standard trade in the owner's library, so the two-beat bass gap, the slow two or four bar trade and B's highs first were never heard), vary.delay_throw, vary.reverb_wash and vary.drop_swap (no clip). Good looks like: a short reel (selecta.planner.reel helpers, all vary.* on) that searches pairs until each of the four plays a non-standard variation, at least two clips each; the owner rates it; the flags whose clips are all good turn on (moves.json default, tests/test_dj_craft_foundation.py VARY_ON, tests/test_move_variations.py HEARD).
