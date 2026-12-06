---
id: T-20261125-5a27
title: Walk the vote's speaker side and a playing dedication in the real Cloud app
area: rooms
status: open
priority: high
who: claude
created: 2026-11-25
source: browser walk of feat/room-social, 2026-11-25
commit:
---

The test harness has no speaker part, so the browser walk stood in for it by calling the API. Not seen in a browser yet: the speaker offering songs after Let the room pick, the winner going into the mix by itself, a dedication showing on phones and the TV while its song plays, and Love that blend after a real hand-over. Good looks like a Cloud e2e spec that runs these in the real Cloud shell with two guests and a paired screen.

2026-12-06: 2026-12-06 (lane rooms): not written blind. The e2e-cloud harness (/harness) has Play here and the room panel but no Requests join loop, so the winner joining the mix and a dedication showing while its song plays need the real local-first Cloud shell (localFirst.ts asLocalFirst + connectOnThisDevice with audio songs, a saved mix playing, a room, two guest contexts and a paired /display). That spec needs a local Playwright run to get its selectors and waits right, which lanes may not do; the lead's browser pass should write and walk it. Server and unit coverage now: tests/test_cloud_rooms_social_edges.py (votes, winners, skips), web/src/views/joinWhileHidden.test.ts (the speaker tab joins a ready pick while hidden).
