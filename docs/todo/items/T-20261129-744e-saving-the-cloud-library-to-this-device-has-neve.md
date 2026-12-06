---
id: T-20261129-744e
title: Saving the cloud library to this device has never run against a real server
area: storage
status: doing
priority: high
who: claude
created: 2026-11-29
source: Cloud storage wording audit, 2026-11-29 (feat/cloud-storage-ux)
commit:
---

What is wrong: after a switch to On this device, Account offers "Save your cloud library to this device" (cloud/RestoreCloudLibrary.tsx). Until this audit it reported every saved song under its place in the list (1, 2, 3) where the server keys migration items by catalogue song id, so the first file saved ended the run with "No such migration item". That is fixed (songs are now matched to the catalogue by fingerprint through GET /local-media/songs, cloud/MusicStorageSettings.tsx) and covered by a unit test with a mocked API, but the whole flow has only ever met mocks.

Still open, found by reading: each song is read whole into memory to check it, so a very large file may fail on a phone; every file already in the chosen folder is hashed in full before the first download; only the top level of the folder is looked at, so a song in a subfolder is downloaded again; a run that stops part way starts its count from zero (the files already saved are recognised, but only after hashing them again); the list stops at 10,000 uploads.

What good looks like: one run on staging (or the e2e Cloud server) with an account that has uploads: switch to On this device, save to a folder, see the count in Account go to zero and the migration complete; then the points above fixed or filed one by one.
