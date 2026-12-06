---
id: T-20261129-a616
title: The account export leaves out the free room's record
area: rooms
status: done
priority: normal
who: claude
created: 2026-11-29
source: Found building the first free room (T-20261126-528f)
commit: be09ddcf
---

Download my data (src/selecta/routes/cloud_export.py) writes rooms.json with room recaps and crowd marks. Since rooms.first_free a workspace may also have one row in room_free_grants: that its free room was hosted, when, and which room, with a keyed hash of the owner's email. That row is the member's data and is not in the export.

Good looks like: rooms.json says first_free: {claimed_at, room_id} when there is a row (never the hash itself, which is a key derived with a server secret and means nothing outside it), the export's manifest counts it, and a test holds it.

2026-12-06: rooms.json first_free {claimed_at, room_id} and a manifest line; tests/test_cloud_account_export.py -k free_room passed
