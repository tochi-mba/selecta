---
id: T-20261201-15af
title: Check drop detection on real songs, then turn drops and the breakdown swap on
area: editor
status: open
priority: normal
who: claude
created: 2026-12-01
source: PR #221 smooth transitions, 2026-12-01
commit:
---

analysis.drops (SongInfo.drop_start_bars: a section 0.12 louder than the 4 bars before it with the low band's share up 0.04) and planner.breakdown_swap ship off: the detector was only checked on synthetic arrangements because the local library is empty (wiped 2026-11-17). Once a real library is analysed (local re-scan, or Cloud song facts), list the detected drops for 20 dance and 20 non-dance songs and check them by bar against the songs; if they land on real drops, turn both on.

2026-12-06: Triage 2026-12-06: analysis.drops and planner.breakdown_swap are already on by default (b6ec6cb3, 2026-12-02, moves.json lines 298 and 309), without the real-song check this item asks for. The check is still wanted; it now tests what ships.
