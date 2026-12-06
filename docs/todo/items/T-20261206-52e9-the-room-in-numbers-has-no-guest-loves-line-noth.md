---
id: T-20261206-52e9
title: The room, in numbers has no Guest loves line: nothing says a room's total loves
area: rooms
status: open
priority: later
who: claude
created: 2026-12-06
source: to-do clear, lane ui, 2026-12-06
commit:
---

MixRecapCard's room variant (views/MixRecapCard.tsx, mounted in rooms/RoomPanel.tsx by T-20261130-60e7) takes guestLoves, the room's total loves from its guests, and leaves the line out when the room does not say. Nothing says it today: the pulse gives one play's loves (rooms/pulse.py), and the recap's counts (rooms/recap.py _counts) give only the top loved songs (LIMIT rules.TOP_SONGS). Good looks like: the recap counts carry the room's total loves (a sum over room_plays.loves, zero when reactions were off), GET /api/rooms/{room_id}/recap returns it, and RoomPanel passes it as guestLoves for the room that just ended; tests in tests/test_room_recap*.py and rooms/RoomPanel.mixRecap.test.tsx.
