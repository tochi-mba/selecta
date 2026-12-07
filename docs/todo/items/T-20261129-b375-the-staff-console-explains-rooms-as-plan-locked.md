---
id: T-20261129-b375
title: The staff console explains Rooms as plan-locked for an account that has its free room
area: admin
status: done
priority: normal
who: claude
created: 2026-11-29
source: Found building the first free room (T-20261126-528f)
commit: bb82c649
---

The staff console's per-account flag explanation (src/selecta/admin/flags_admin.py, explain_user) works out what the plan includes with plans.entitled_flags(plan, version). Since rooms.first_free, a workspace whose plan has no Rooms is also entitled to the Rooms flags while its one free room is available, open, or ended less than a day ago (flags/cloud_gate.py, _with_first_room). The console does not add that, so for a Free or Standard account it says Rooms are locked by the plan while the member's own pages have them on.

Good looks like: the console decides with the same entitlement as the member's pages (cloud_gate has the helper), and says in words when a Rooms flag is on because of the free room, with where that room stands (available, in use, used and when).

2026-12-06: explain_user uses cloud_gate.entitled_with_first_room and returns free_room words; FlagsPage shows them; test_the_trace_says_rooms_come_from_the_free_room passed (SQLite)
