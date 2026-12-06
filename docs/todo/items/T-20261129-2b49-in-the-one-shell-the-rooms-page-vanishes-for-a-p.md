---
id: T-20261129-2b49
title: In the one shell the Rooms page vanishes for a plan without Rooms, even with a room open
area: shell
status: done
priority: normal
who: claude
created: 2026-11-29
source: Found building the first free room (T-20261126-528f)
commit: d464d89f
---

In the shared shell (CloudShell), the Rooms place needs the rooms flag on (web/src/shell/manifest.ts), and CloudShellPages shows 'That page isn't part of your account' for /rooms when it is off. The room session in CloudShell.tsx is switched off the same way (roomsOn needs no plan lock).

So two people lose a page they should have:
1. A host who downgrades with a room still open. docs/saas/11a-devices-and-rooms.md says the room stays on their Rooms page with a line saying so; in the one shell they cannot reach it, although the room is still running and guests are still in it. The legacy rail and the test harness still show it (RoomPanel handles a locked plan with a room open).
2. A host whose free room (rooms.first_free) ended more than a day ago. For the first day they keep the page, with tonight in numbers and the line that the free room is used. After that /rooms is gone and so is the recap, though GET /api/room-recaps still answers.

Good looks like: /rooms stays reachable whenever the account has a room open or has hosted one, showing RoomPanel (which already draws the locked teaser, the room after a downgrade, the recap, and the used free room). The rail entry can stay hidden for a plan without Rooms; the address should not be 'not on this account'. Files: web/src/shell/manifest.ts, web/src/cloud/CloudShellPages.tsx, web/src/cloud/CloudShell.tsx (roomsOn).

2026-12-06: lane ui. /rooms opens RoomPanel while a plan locks Rooms (shell/manifest.ts whenLocked 'address', lockedMoreDestinations); More and Ctrl K still leave it out. The room session runs for a kept room, reading once and then only while it is open (useRoomSession idle), so the Room open line leads back to it. RoomPanel keeps past recaps above the used free room or teaser when feature_locks names the plan for rooms.recap. Rooms off by a rule still says not on this account. Tests: manifest.bf, useRoomSession.idle, RoomPanel.firstFree, CloudShell -t Rooms.
