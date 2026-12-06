---
id: T-20261203-2e7b
title: Close the smaller cloud library gaps from the engine audit
area: library
status: done
priority: normal
who: claude
created: 2026-12-03
source: docs/research/engine-audit-2026-12.md (DJ craft programme, 2026-12-03), finding C17
commit: 9ff67c2a
---

Three small gaps. (1) audio_id is skipped when a seam job finds a shared analysis hit, so the song keeps no audio_id. (2) song_from_analysis drops the rhythm, vocal and tone arrays, so a song rebuilt from a stored analysis plans with less than the original. (3) best_seam can need about 100 renders for one pair; cap the search or share renders between candidates. Good: each has a fix and a targeted test.

2026-12-06: Done. (1) A shared analysis hit carries the shared copy's audio id into the job (hosted_render._analysis_spec) and the worker answers with it, so plan_mix keeps the song's audio_id. (2) song_from_analysis keeps the drum pattern, voice and tone arrays the file holds, under the flags load_song reads them under. (3) The older seam path (engine_seams.best_seam) now keeps to the C9 render budget like the core path: past the deadline no move is tried and the cut or best take plays. tests/test_hosted_refresh.py covers all three.
