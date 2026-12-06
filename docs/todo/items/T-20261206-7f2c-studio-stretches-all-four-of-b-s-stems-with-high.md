---
id: T-20261206-7f2c
title: Studio stretches all four of B's stems with high-quality Rubber Band even when the two songs share a tempo
area: editor
status: open
priority: normal
who: claude
created: 2026-12-06
source: to-do clear, lane ci, 2026-12-06
commit:
---

Profiling tests/test_mix_mixes.py::test_a_seam_says_what_was_tried_before_what_it_landed_on (two copies of one 120 bpm synthetic song) with a fake separator: studio.prepare_session spends 40 s of 67 s in dsp.stretch_to_warp, about 10 s per lane, pedalboard.time_stretch(high_quality=True) at a ratio of 1; render_shape adds 14 s. A stem_arrange seam or a Studio session between same-tempo songs pays this on every Desktop. Good looks like: a measured choice (skip the stretch when every warp slope is 1 and there is no key move, or stretch once and share it), with a listening check that the seam sounds the same, and the two vocal ride tests then finishing in seconds.
