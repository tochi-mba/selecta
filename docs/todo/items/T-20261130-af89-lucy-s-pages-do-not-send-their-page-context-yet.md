---
id: T-20261130-af89
title: Lucy's pages do not send their page context yet, apart from Harmonic
area: lucy
status: done
priority: normal
who: claude
created: 2026-11-30
source: PR #210 phase 4
commit: 928d777d
---

Only the Harmonic page calls useLucyPageContext. Listen, Studio, Library, Mixes and Rooms send no page context, so Lucy's checked seeds there come from the server alone ($playing and $nextSeam from the playback session, $taste) and $selected, $selectedSeam and the Rooms slice ($requests, room.requests) never fire from those pages. Good looks like: each page sends surface, label, mixId, playingSongId and playingIndex, selectedSongIds, selectedSeamIndex (counted from 1) and roomId, and a browser check sees the seeded names in a turn.

2026-11-30: LucyPageHooks sends Listen, Studio, Library and Rooms context through useLucyPageContext (flag lucy.page_hooks); Studio names a transition only in the current mix. The browser check of seeded names is in the lane report for the lead.
