---
id: T-20261129-f5e6
title: Lucy says a cloud library song will only play once a device that has it is open
area: lucy
status: done
priority: normal
who: claude
created: 2026-11-29
source: stale-truth audit 2026-11-29
commit: 4ea1e862
---

src/selecta/lucy/cloud_tools.py mark_where marks a song not_on_an_open_device when no open device reports holding it, and her prompt tells her to say it will only play once a device that has it is open. It reads only device reports (local_song_availability). A song whose only copy is in the cloud library (local_media/places.py copy_ids finds it) plays from there on any signed-in device when cloud.catalogue_play is on, so the warning is untrue for it. Good: a song with a live cloud copy is not marked when the account's devices can play cloud songs; a test for a mixed library.

2026-12-06: mark_where skips songs with a cloud copy (store.cloud_copies), matching the plan path's where; mixed-library test in tests/test_local_media_cloud_copies.py. Not gated on cloud.catalogue_play, as the plan path's where is not.
