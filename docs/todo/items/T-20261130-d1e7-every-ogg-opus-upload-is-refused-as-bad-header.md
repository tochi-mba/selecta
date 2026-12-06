---
id: T-20261130-d1e7
title: Every Ogg Opus upload is refused as bad_header
area: storage
status: done
priority: high
who: claude
created: 2026-11-30
source: perf sweep 2026-11-30 (branch perf/sweep)
commit: 6c950dba
---

A real Ogg Opus file (made with ffmpeg -c:a libopus, 2.6 MB, 223 s) is refused by the upload check with rejection code bad_header. mutagen's OggOpus info has no sample_rate, so audio_check._header reads 0 and the 8,000 Hz floor refuses it. .opus is an accepted extension (storage/uploads.py). Not fixed in the sweep because it changes what the sandbox accepts. Good looks like: Opus is read as 48,000 Hz (what every Opus decoder produces), still decoded in full by the sandbox, with an Opus file in tests/upload_hostile_files.py GOOD.

2026-12-06: audio_check reads Opus at 48 kHz and counts libsndfile's decode at the Opus decoder rate it picks; opus in GOOD; test_cloud_upload_sandbox.py passes (93 passed, run with the child importing this branch)
