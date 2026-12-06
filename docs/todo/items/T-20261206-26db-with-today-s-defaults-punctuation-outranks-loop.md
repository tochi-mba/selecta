---
id: T-20261206-26db
title: With today's defaults, punctuation outranks loop room and natural blends at a strong exit
area: editor
status: open
priority: normal
who: claude
created: 2026-12-06
source: to-do clear, lane planner, 2026-12-06
commit:
---

Found while fixing T-20261201-2f11. On tests/test_transition_craft_2.py's synthetic table with default flags (smart routing on), the DJ craft and energy moves score above the long blends whenever A has an 'after chorus' exit into B's chorus: on 'long outro, 3.2 percent' drop_swap 0.923, reverse_reverb 0.922, backspin 0.921 and acapella_out 0.897 rank above bass_swap_blend 0.871 (20th); on 'short outro, same tempo' loop_room 0.915 ranks 7th behind drop swap, reverse swell and backspin. The cause is 9896ef60's raised tempo-free fits plus their chorus-landing bonuses, against the owner's ratings (8-bar-or-longer overlaps within 4.5 percent liked 16 in 19; tempo-free moves 4 of 11 over reels 1 and 2). The tempo bridge now leads its pairs by rule (choose._bridge_first). Good looks like: measure on a copy of the owner's rated seams which of the two orders the ratings support (selecta calibrate's saved pair facts), and if blends win, extend the bridge-first rule to loop room and natural 8-bar blends, keeping the mix's variety deltas outside it so a mix still rotates.
