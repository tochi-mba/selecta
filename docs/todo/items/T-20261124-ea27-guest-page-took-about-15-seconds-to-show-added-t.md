---
id: T-20261124-ea27
title: Guest page took about 15 seconds to show Added to the mix
area: rooms
status: done
priority: normal
who: claude
created: 2026-11-24
source: staging walkthrough 2026-11-24, Rooms
commit: 393e12c7
---

The host pressed Add to mix; the guest's request stayed on Accepted, waiting for the host for about 15 seconds. It should change within a second or two.

2026-12-06: Cause: the guest page's 5 s read (guest/main.ts POLL_MS) on top of the host's 5 s join loop. The guest now reads every 1.5 s while a request of theirs has just been accepted (guest/quickPoll.ts, at most 90 s), staying inside GUEST_READ_PER_GUEST; the host side joins at once in a hidden speaker tab since 4891. There is no guest event stream to subscribe to. web/src/guest/quickPoll.test.ts passed.
