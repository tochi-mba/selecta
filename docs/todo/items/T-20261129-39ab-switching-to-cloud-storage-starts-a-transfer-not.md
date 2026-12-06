---
id: T-20261129-39ab
title: Switching to Cloud storage starts a transfer nothing carries out
area: storage
status: done
priority: high
who: claude
created: 2026-11-29
source: Cloud storage wording audit, 2026-11-29 (feat/cloud-storage-ux)
commit: 8784857f
---

What is wrong: PUT /api/account/music-storage with mode cloud (identity/music_storage.py switch_mode) opens a migration with one item for every song on the member's devices, pending unless a copy with the same fingerprint is already in the cloud library. Nothing in the web app ever leases those items (POST .../migration/lease has no caller) and the upload queue (cloud/cloudUploadQueue.ts) never reports an uploaded song against its item, so the migration stays active for good and its count is right only at the moment of the switch. The Account card used to print it as "0 of N songs ready in Cloud", a number no upload ever moved.

What was done here: the card says nothing for a switch to Cloud storage (cloud/musicStorageMode.ts migrationProgressLine) and instead says, in words, that songs on your devices stay where they are until you upload them.

What good looks like: one of two things, decided and built. Either a switch to Cloud storage makes no migration at all (it uploads nothing by itself, which is what the member is now told), or the upload queue reports each accepted song (state verified, with its asset id) so the migration completes and a true count can be shown again. Whichever is chosen needs a PostgreSQL test (see T-20261129-911d).

2026-12-06: Chose the first good: a switch to Cloud storage makes no migration (music_storage.switch_mode starts one only for a switch to device, _start_restore), supersedes one still going, and describe() no longer reports a cloud migration left from before. ADR-0465 has a dated note. tests/test_phase3_storage_mode.py (both databases via cloud_engine; SQLite half passed here, both new cases fail without the change).
