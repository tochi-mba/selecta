---
id: T-20261204-5e2a
title: _at_corrected_tempo drops the extra bar arrays
area: library
status: done
priority: normal
who: claude
created: 2026-12-04
source: PR #231 (DJ craft) agent findings
commit: 3691e76e
---

Tone and other extra arrays are lost when tempo is corrected. Good: they are kept.

2026-12-06: _at_corrected_tempo now moves every per-bar array with the bars (analysis.song.CORRECTED_BAR_ARRAYS: the five song arrays plus vocal, keyness, centroid, sub-bass and both tone arrays); an optional array that never fitted the bars is dropped, not stretched. Test: tests/test_api_contracts.py::test_a_corrected_tempo_moves_every_bar_array_with_the_bars_so_the_song_keeps_them.
