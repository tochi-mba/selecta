---
id: T-20261206-64eb
title: Measure how many distinct songs staging workspaces mix in 30 days, and tune each plan's derived floor
area: storage
status: open
priority: normal
who: claude
created: 2026-12-06
source: to-do clear, lane storage, 2026-12-06
commit:
---

Each plan's derived budget is now at least room for MIX_SONGS songs' playback files (src/selecta/storage/eviction.py: Free 50, Plus 150, Pro 300, at 45 MB a song; T-20261126-0ac7), sized from sums because staging was asleep (weekend). On a weekday with staging awake, read staging's database (a copy, read only): for each workspace, the distinct songs whose playback files were used in the last 30 days (artifacts kind playback, last_used_at), their sizes (mean size_bytes per playback file), and how often eviction removed a playback file that play.proxy then made again within the month (storage.derived_gc audit events and play.proxy jobs per input hash). Good: MIX_SONGS and PLAYBACK_FILE_BYTES set from those numbers (the 90th percentile workspace per plan fits its floor), the costs beside MIX_SONGS updated, and the test in tests/test_cloud_storage_eviction.py following them.
