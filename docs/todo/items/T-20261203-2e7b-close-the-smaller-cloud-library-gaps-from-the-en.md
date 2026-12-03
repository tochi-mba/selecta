---
id: T-20261203-2e7b
title: Close the smaller cloud library gaps from the engine audit
area: library
status: open
priority: normal
who: claude
created: 2026-12-03
source: docs/research/engine-audit-2026-12.md (DJ craft programme, 2026-12-03), finding C17
commit:
---

Three small gaps. (1) audio_id is skipped when a seam job finds a shared analysis hit, so the song keeps no audio_id. (2) song_from_analysis drops the rhythm, vocal and tone arrays, so a song rebuilt from a stored analysis plans with less than the original. (3) best_seam can need about 100 renders for one pair; cap the search or share renders between candidates. Good: each has a fix and a targeted test.
