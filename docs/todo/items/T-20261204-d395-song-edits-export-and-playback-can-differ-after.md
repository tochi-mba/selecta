---
id: T-20261204-d395
title: Song edits: export and playback can differ after a failed seam
area: library
status: open
priority: normal
who: claude
created: 2026-12-04
source: PR #231 (DJ craft) agent findings
commit:
---

After a failed seam the browser's entered time comes from its fade but the timeline restarts the song at 0; setmix trims a clip's preview tail; a song-to-song join after a failed seam is still a butt-join. Good: both play the same.
