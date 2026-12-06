---
id: T-20261125-3a03
title: Room feed tempo or beat for the display and guest playing marks
area: rooms
status: done
priority: normal
who: claude
created: 2026-11-25
source: Feel build, 2026-11-25
commit: 519454db
---

The playing marks on the TV display (display.css .d-eq) and the guest page (guest.css .g-eq) stand still at three heights because the room feed carries no tempo or beat, and ADR-0477 rule 4 lets only measured music move. If the host's speaker could publish the playing song's analysed tempo and the session clock's beat phase in the room feed, both pages could pulse the bars on real beats (capped at three a second, off under reduced motion). Needs a server field first; until then the still mark is correct.

2026-12-06: The pulse carries beat {bpm, since} for a steady confident or corrected tempo (rooms/tempo.py, flag rooms.feed_tempo); display d-beat and guest g-beat pulse at it, capped at 3 a second, still under reduced motion. Phase is anchored at the play's start; true beat phase needs the speaker, filed as T-20261206-4a2d. tests/test_rooms_screen_care.py and web/src/rooms/beat.test.ts passed.

2026-12-06: 2026-12-06: the first version used CSS loops (d-beat, g-beat), which gp-0257-motion forbids for anything that follows the music; 82569511 replaced them with script-marked beats (rooms/beat.ts keepBeat, data-hit) on motion tokens.
