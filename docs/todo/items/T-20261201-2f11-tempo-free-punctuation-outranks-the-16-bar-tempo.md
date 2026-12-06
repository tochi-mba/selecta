---
id: T-20261201-2f11
title: Tempo-free punctuation outranks the 16-bar tempo bridge on a 6 percent pair
area: editor
status: doing
priority: high
who: claude
created: 2026-12-01
source: PR #221 test run, 2026-12-01
commit:
---

On main (with the newer moves and this PR's planner rules off), tests/test_transition_craft_2.py's 'long outro, 6 percent' pair ranks tempo-free punctuation above the 16-bar tempo bridge: delay_throw 0.848, echo_out 0.844, reverb_wash 0.840, tempo_bridge 0.802 (exit 32 'after chorus into chorus' versus the bridge's exit 48 'outro into before chorus'). The test expects the bridge first, and the owner's ratings agree: echo out was 'probably the WORST', delay throw 'horrible', and blends of 8+ bars within the tempo gate were 84% Good. It went unnoticed because CI's Python shards were skipped while Lint failed. Find the change on main that lifted punctuation (likely 9896ef60 'mix-aware DJ variety and creative move rotation' or the motivated-punctuation reasons), restore blends-first for gaps the bridge can carry, then remove the strict xfail on test_a_pair_six_percent_apart_gets_a_sixteen_bar_bridge_and_ten_percent_gets_none.
