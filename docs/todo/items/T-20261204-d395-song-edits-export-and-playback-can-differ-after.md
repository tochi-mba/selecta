---
id: T-20261204-d395
title: Song edits: export and playback can differ after a failed seam
area: library
status: done
priority: normal
who: claude
created: 2026-12-04
source: PR #231 (DJ craft) agent findings
commit: be4f997a
---

After a failed seam the browser's entered time comes from its fade but the timeline restarts the song at 0; setmix trims a clip's preview tail; a song-to-song join after a failed seam is still a butt-join. Good: both play the same.

2026-12-06: Local export: with transitions made ahead, a boundary without a usable clip plays playback's three-second fallback fade (it played the 30 ms crossfade). Hosted export timeline: a failed hand-off joins its two songs with that fade (new "fade" join in workers/export_join, centred on the cut), the next song's edit is asked from the fade's end and the one before up to where the fade out begins, as playback's askEdit and settledAt do; the page's timeline is unchanged. render.setmix plays every clip whole, as the player does. Tests: tests/test_song_edits.py, tests/test_setmix.py, web/src/engine/render.test.ts.
