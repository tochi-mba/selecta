---
id: T-20261203-cbe9
title: Raise dynamic songs to -14 LUFS with a per-song true-peak limiter on playback files
area: library
status: open
priority: normal
who: claude
created: 2026-12-03
source: docs/research/engine-audit-2026-12.md (DJ craft programme, 2026-12-03), finding C12
commit:
---

Songs are gained so their sample peak sits at -1 dBFS, but the clip limiter works to -1.1 dBTP, which leaves a step at joins. Dynamic songs that cannot reach -14 LUFS under a -1 dBFS peak also fail entry-level checks. Good: playback files for dynamic songs are raised to -14 LUFS with a per-song true-peak limiter (-1 dBTP, -2 if louder), the gain is exactly 1 at clip edges, and both engines agree. The programme's lane L4 only fixes the clip-limiter step; this per-song raise is the follow-up.
