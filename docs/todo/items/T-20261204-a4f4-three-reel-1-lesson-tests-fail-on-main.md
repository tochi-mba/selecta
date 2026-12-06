---
id: T-20261204-a4f4
title: Three reel-1 lesson tests fail on main
area: library
status: done
priority: normal
who: claude
created: 2026-12-04
source: PR #234 targeted runs, 2026-12-04
commit: c9418594
---

Three tests in tests/test_first_reel_lessons.py fail on main (b36e74de) as well as on PR #234: test_bass_swap_waits_longer_for_a_bass_heavy_incoming_section (swap_at is exactly 0.5, the test wants more), test_big_tempo_gaps_refuse_tempo_free_moves_but_still_play (a delay throw is still offered across a big tempo gap) and test_tempo_free_moves_refuse_to_land_on_a_cold_intro (entry bar 0 is still offered). Likely the same cause as the two echo-tail tests PR #234 fixed: a planner flag turned on since (planner.move_shaping and friends, 2026-12-01) changes what these reel-1 lessons check, or the synthetic songs read as instrumental. Good looks like: each lesson still holds with today's defaults (fix the code if the lesson broke, or the test if only its setup is stale), and the file passes.

2026-12-06: 2026-12-06: tests 2 and 3 were a regression: smart routing (b6ec6cb3) had made the tempo-free gap gate and the cold-intro gate penalties; both refuse again in either mode (planner_core/choose.py _tempo_free_landing), and the smart fallback brakes a 32 percent slowdown instead of cutting dry. Test 1 re-baselined on purpose: move shaping trades the bass on a 4-bar phrase line, so an 8-bar overlap trades at bar 4; the lean holds in shape_for, on a 32-bar blend and with shaping off. tests/test_first_reel_lessons.py 15 passed; test_transition_craft, test_dj_craft_foundation, test_hosted_brain, test_audio_fixtures, test_render pass. Also fixed test_hosted_brain's stale worker hash (no tone).
