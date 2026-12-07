---
id: T-20261204-5237
title: planner.mix_variety renders a hosted mix's hand-offs one after another
area: library
status: done
priority: normal
who: claude
created: 2026-12-04
source: PR #231 (DJ craft) agent findings
commit: 38f519df
---

Exports take about N-1 sequential renders with it on, and playback counts only seams it asked for (hand-offs before the first, device or live seams count nothing; pairKey lacks at; catalogue and server lengths differ), so keys can differ from the export's. Good: estimates say so and both sides count the same mix before the flag goes on.

Done, 6 Dec 2026 (lane flagproof). Fix in 4ad4dcae: the hosted estimate lays hand-offs waiting their turn one after another (hosted_estimate.mix_estimate in_turn) and the track list says a hand-off waits for the one before it; the player asks earlier hand-offs for their answers alone (standard lane, no clip) so a player that starts part way counts the same mix as the export, and pairKey keys each job by its second of the mix (both sides count songs' own lengths and round to the second). Then planner.mix_variety and planner.drop_lift were defaulted on: with both on, 222 planner, craft, drop lift, hosted parity and mix tests pass, and tests/test_device_render_golden.py finds the committed fixtures unchanged (no regeneration). Both are sound-changing (they are in SEAM_BASELINE), so seam keys change; tests/test_dj_craft_foundation.py::test_the_craft_flags_ship_as_the_listening_left_them now fails on planner.drop_lift until the lead updates the shipped-flags record, which this lane was told not to edit.

2026-12-06: fix 4ad4dcae (estimate in turn, player counts the same mix as the export, pairKey by second); flags on in 38f519df; 222 planner and hosted tests pass with both on, goldens unchanged; shipped-flags record awaits the lead
