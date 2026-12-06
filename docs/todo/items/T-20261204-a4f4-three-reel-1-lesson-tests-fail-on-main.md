---
id: T-20261204-a4f4
title: Three reel-1 lesson tests fail on main
area: library
status: doing
priority: normal
who: claude
created: 2026-12-04
source: PR #234 targeted runs, 2026-12-04
commit:
---

Three tests in tests/test_first_reel_lessons.py fail on main (b36e74de) as well as on PR #234: test_bass_swap_waits_longer_for_a_bass_heavy_incoming_section (swap_at is exactly 0.5, the test wants more), test_big_tempo_gaps_refuse_tempo_free_moves_but_still_play (a delay throw is still offered across a big tempo gap) and test_tempo_free_moves_refuse_to_land_on_a_cold_intro (entry bar 0 is still offered). Likely the same cause as the two echo-tail tests PR #234 fixed: a planner flag turned on since (planner.move_shaping and friends, 2026-12-01) changes what these reel-1 lessons check, or the synthetic songs read as instrumental. Good looks like: each lesson still holds with today's defaults (fix the code if the lesson broke, or the test if only its setup is stale), and the file passes.
