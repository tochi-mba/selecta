---
id: T-20261130-0613
title: Lucy: ask rooms.lucy_requests before reading a room's requests
area: lucy
status: done
priority: high
who: claude
created: 2026-11-30
source: PR #210 Phase 6
commit: e0b8d720
---

From plan catalogue v3, Lucy weaving room requests is Pro only (flag rooms.lucy_requests, plan-gated by billing/plans.py PRO_ROOM_FLAGS; v1 and v2 keep it through plans.grandfathered_flags). src/selecta/lucy/cloud_requests.py reads a room's requests without asking it. Add the check (cloud_gate or the bound flags) before reading, so a Plus room's requests are not woven. The Billing lane could not edit lucy/**.

2026-12-06: The turn decides rooms.lucy_requests for the account and CloudData.room reads nothing when it is off; the room.requests step says the feature comes with Pro rooms. tests/test_lucy_cloud_seeds.py -k room: 3 passed.
