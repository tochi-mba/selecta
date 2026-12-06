---
id: T-20261204-ce7f
title: The entry level check may be wrong for cut-style moves
area: library
status: done
priority: normal
who: claude
created: 2026-12-04
source: PR #231 (DJ craft) agent findings
commit: 2b5c17f0
---

It fails every synthetic cut case. Good: confirm the rule suits a cut.

2026-12-06: Confirmed the rule suits a plain cut: it reads the level step either side of the cut, which a cut cannot hide; with the kit's loudness fixed (T-20261204-a652) every synthetic plain cut, echo out, delay throw, brake and spin reads 0.46 to 0.86 dB, and none of the owner's 56 rated cut-style seams (7 cut on one, 30 echo out, 18 delay throw, 1 word cut) ever failed it (largest +2.3 dB). It was wrong for the cuts that thin A on purpose: on level-matched songs the filter drop read 9.22 dB, the loop roll 4.00, the drop swap 3.48, so all three always failed. audit.entry_before_shaping (on, evidence in its about) marks meta.entry_from in the finishing pass and both audits read A before it: 0.66, 0.23, 2.92. tests/test_entry_level.py (6) and web/src/dsp/render/entryLevel.test.ts (4) pass; test_dj_craft_foundation, test_drop_lift, test_move_variations, test_hosted_pairs, test_r11_list_speed pass. The drop swap's remaining 2.9 dB is its 70 Hz high-pass from the clip's first sample, filed as T-20261206-bdd7. docs/flags.md needs the lead's regeneration for the new flag.
