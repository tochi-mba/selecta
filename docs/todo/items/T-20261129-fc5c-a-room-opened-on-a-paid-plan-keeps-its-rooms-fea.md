---
id: T-20261129-fc5c
title: A room opened on a paid plan keeps its Rooms features after a drop to Free while the free room is unused
area: rooms
status: done
priority: normal
who: claude
created: 2026-11-29
source: CI green lane, 2026-11-29 (fix/ci-green)
commit: 0265c8f5
---

rooms.first_free gives a workspace with no Rooms on its plan the Rooms flags while its one free room is unused (rooms/first_free.py, extra_flags). So a host who opens a room on Premium and then drops to Free keeps votes and the other Rooms features in that open room, and the free room is still unspent. tests/test_cloud_rooms_api.py::test_guest_votes_follow_the_hosts_own_flag_decision_not_the_build only passes with rooms.first_free named off. Owner to decide whether that open room should count as the free one, lose its Rooms features, or stay as it is.

2026-12-06: Decided under the owner's 6 Dec delegation, using the owner sheet's recommended answer; reply to undo. The open room keeps its Rooms features until it ends (rooms.keep_opening_features); it does not spend the free room.
