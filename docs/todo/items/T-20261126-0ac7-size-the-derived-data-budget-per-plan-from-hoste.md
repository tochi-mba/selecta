---
id: T-20261126-0ac7
title: Size the derived-data budget per plan from hosted playback files
area: storage
status: done
priority: normal
who: claude
created: 2026-11-26
source: hosted gaps, walkthrough section 11
commit: 16a252c5
---

Eviction keeps derived data within 15 percent of plan storage (storage/eviction.py). Hosted playback files are about 40 MB a song (24-bit FLAC), so a 1,000-song library is 40 GB against a 1.5 to 15 GB budget and eviction will remake playback files for most mixes (15 to 35 s of cpu-light each). The collector now also expires playback files unused for 30 days. Good: a per-plan budget chosen from measured staging libraries, or playback files counted outside the share, with the cost of each choice written down.

2026-12-06: The derived budget is now the larger of 15% of plan storage and a floor per plan: room for MIX_SONGS songs' playback files (Free 50, Plus 150, Pro 300 at 45 MB, storage/eviction.py), with the cost of each choice written beside it (at most 3.4, 10 and 20 cents a month of R2 a workspace, against about $0.0005 of cpu-light per remade file). Staging's measurement to tune the floors is T-20261206-64eb. test_cloud_storage_eviction.py 17 passed (PostgreSQL halves in CI).
