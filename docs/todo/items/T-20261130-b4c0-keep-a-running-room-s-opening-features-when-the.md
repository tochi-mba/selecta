---
id: T-20261130-b4c0
title: Keep a running room's opening features when the plan changes mid-room
area: rooms
status: done
priority: normal
who: claude
created: 2026-11-30
source: PR #210 Phase 6
commit: 74f66c88
---

A running room keeps its guest cap and length, but its Pro-only features (TV stage, rounds, Vibe Pulse, dedications) are plan flags decided per request, so a Pro host whose plan drops to Plus while a Party Room runs loses them mid-room. Keep the room flags the room opened with while it runs (first_free.extra_flags is the hook; the pass room already does this).

2026-12-06: RoomSettings.opened_with set at opening from RoomEntitlement.room_flags, kept by the gate in first_free.extra_flags while the room runs; flag rooms.keep_opening_features; tests/test_cloud_rooms_api.py -k keeps_its_opening passed
