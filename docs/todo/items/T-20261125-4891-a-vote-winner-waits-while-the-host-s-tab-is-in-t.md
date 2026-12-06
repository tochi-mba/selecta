---
id: T-20261125-4891
title: A vote winner waits while the host's tab is in the background
area: rooms
status: done
priority: normal
who: either
created: 2026-11-25
source: ADR-0488 build, 2026-11-25
commit: 752c880b
---

The room's pick joins the mix through the Requests join loop, which by design never changes the mix from a hidden tab. At an unattended party with the speaker's tab in the background the winner sits in Requests until the host returns, and guests see Going into the mix. Decide whether a room's pick may join from a hidden tab while that tab is the one making the sound.

2026-12-06: Fixed on the speaker-tab path: useRequests' consider loop runs in a hidden tab when that tab's own player is playing (Playback.audible, requestWords.mayJoinWhileHidden; flag requests.join_while_hidden). A tab playing audio is not throttled by the browser, so the 5 s check keeps running. web/src/views/joinWhileHidden.test.ts and RequestsJoining.test.tsx passed.
