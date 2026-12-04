---
id: T-20261204-210a
title: A reel for the four move variations nobody has heard yet
area: library
status: done
priority: normal
who: owner
created: 2026-12-04
source: PR #234, reel move-variations-1
commit:
---

Reel move-variations-1 (2026-12-04) turned ten vary.* flags on: every clip was rated good. Four stay off because no clip played a varied version of them: vary.bass_swap_blend (both bass swap picks chose the standard trade in the owner's library, so the two-beat bass gap, the slow two or four bar trade and B's highs first were never heard), vary.delay_throw, vary.reverb_wash and vary.drop_swap (no clip). Good looks like: a short reel (selecta.planner.reel helpers, all vary.* on) that searches pairs until each of the four plays a non-standard variation, at least two clips each; the owner rates it; the flags whose clips are all good turn on (moves.json default, tests/test_dj_craft_foundation.py VARY_ON, tests/test_move_variations.py HEARD).

2026-12-04: Reel move-variations-2 made and rated 2026-12-04: delay throw, reverb wash and drop swap variations on (the small room, one-beat send, brighter room and two-beat breath rated bad and taken out). Left: the owner rates clip 08 (bass swap with a two-beat bass gap, http://127.0.0.1:8769/); good turns vary.bass_swap_blend on, bad takes the gap out. The slow trade had one candidate pair in the library (Gloria Gaynor into Kelly Marie), and it failed the audit.

2026-12-04: Clip 08 (the two-beat bass gap) rated good 2026-12-04: vary.bass_swap_blend on, so every vary.* flag is on. The slow trade's only candidate pair (Gloria Gaynor into Kelly Marie) fails on beat alignment with or without the variation, so it has not been heard.
