---
id: T-20261204-7673
title: Smart routing may pick a 16-bar key-moved blend over bars the member did not confirm
area: library
status: done
priority: normal
who: claude
created: 2026-12-04
source: PR #231 (DJ craft) agent findings
commit: ff3e8226
---

test_key_moved_blend now accepts 8 or 16 bars. Good: confirm this is intended or limit it to confirmed bars.

2026-12-06: 2026-12-06: limited to the confirmed bars. A key-moved blend is now the shared bars alone (chord_answers.MOVED_LENGTHS, on_the_chords, lined_cues); as-recorded blends keep their 1, 2 and 4 times forms. Where the pair's own blend lengths leave the heard overlap out, the chooser still offers it to that blend alone (choose._heard_length). The code landed in the lead's WIP commit ff3e8226; the message and the last test change are 25fcd3ca. tests/test_key_moved_blend.py (first option is the 8-bar key-moved blend; new test_a_family_that_blends_longer_still_gets_the_overlap_the_member_heard) and test_harmonic_answers_shape_mixes.py (two failures that predate this, re-baselined) pass.
