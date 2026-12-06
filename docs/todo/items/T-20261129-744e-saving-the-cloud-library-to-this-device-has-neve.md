---
id: T-20261129-744e
title: Saving the cloud library to this device has never run against a real server
area: storage
status: done
priority: high
who: claude
created: 2026-11-29
source: Cloud storage wording audit, 2026-11-29 (feat/cloud-storage-ux)
commit: 1df7d5cc
---

What is wrong: after a switch to On this device, Account offers "Save your cloud library to this device" (cloud/RestoreCloudLibrary.tsx). Until this audit it reported every saved song under its place in the list (1, 2, 3) where the server keys migration items by catalogue song id, so the first file saved ended the run with "No such migration item". That is fixed (songs are now matched to the catalogue by fingerprint through GET /local-media/songs, cloud/MusicStorageSettings.tsx) and covered by a unit test with a mocked API, but the whole flow has only ever met mocks.

Still open, found by reading: each song is read whole into memory to check it, so a very large file may fail on a phone; every file already in the chosen folder is hashed in full before the first download; only the top level of the folder is looked at, so a song in a subfolder is downloaded again; a run that stops part way starts its count from zero (the files already saved are recognised, but only after hashing them again); the list stops at 10,000 uploads.

What good looks like: one run on staging (or the e2e Cloud server) with an account that has uploads: switch to On this device, save to a folder, see the count in Account go to zero and the migration complete; then the points above fixed or filed one by one.

2026-12-06: Ran the browser's whole flow against the real cloud app (tests/test_phase3_storage_mode.py, real routes and database, the fake object store): it found the card asked for 200 uploads a page, which the server refuses, so it never loaded on a real account. Fixed that and each listed point: uploads and songs read to the end; the run takes the songs still to save from the account a few at a time (migration lease), so a stopped run carries on where it was and the count starts from what is left, and a device takes back at once what it held; folder files found by size first and read only then, in folders inside the chosen one too; downloads streamed, checked, and thrown away whole when wrong; Account counts down live. The switch's list now finds a cloud copy under any known file of the song and never a venue's. MusicStorageSettings.test.tsx 17 passed; test_phase3_storage_mode.py 8 passed (SQLite; PostgreSQL in CI). The run in a real browser on staging is filed as its own to-do.
