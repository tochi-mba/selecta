---
id: T-20261130-60e7
title: Mount MixRecapCard on Listen and in Rooms
area: shell
status: done
priority: normal
who: claude
created: 2026-11-30
source: PR #210 Phase 7 Landing lane
commit: 4c072fc1
---

web/src/views/MixRecapCard.tsx (flag listen.mix_recap) is built and tested but not mounted, because its mount points are in other lanes' files. Mount it after a set on Listen (views/Now.tsx, beside FirstListenRecap: kind='set', mix, heard=blendsThisVisit(), shown when now.phase is idle) and when a room ends (rooms/RoomPanel.tsx, beside RoomRecap: kind='room', guestLoves = the room's total loves). Done when both show in a browser with real heard blends and the flag off hides them.

Update 2026-11-30 (lead): mounted on Listen in views/Now.tsx once the music stops (kind="set", heard from blendsThisVisit()). Still open: the room variant. rooms/RoomPanel.tsx has no mix or heard blends for the room (the host's player holds them), so kind="room" needs that mix passed in from the shell before it can be mounted beside RoomRecap.

2026-12-06: lane ui. The room variant is mounted in rooms/RoomPanel.tsx beside RoomRecap once a room ends, kind room, mix from the shell's RequestsContext playback, heard = the blends heard while the room was open (views/mixRecap.ts noteRoomOpen/noteRoomClosed, marked by CloudShell from its room session, so a set played before the room is not counted). With listen.mix_recap off, or nothing heard in the room, it is not drawn. Guest loves are left out until the server says a room's total (filed). Tests: rooms/RoomPanel.mixRecap.test.tsx, views/MixRecapCard.test.tsx, RoomPanel.test.tsx. Browser check for the lead: end a room after hearing blends in it.
