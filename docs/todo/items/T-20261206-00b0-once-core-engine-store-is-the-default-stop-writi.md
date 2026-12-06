---
id: T-20261206-00b0
title: Once core.engine_store is the default, stop writing features/{song_id}.npz and move the old files into the store
area: storage
status: open
priority: normal
who: claude
created: 2026-12-06
source: to-do clear, lane storage, 2026-12-06
commit:
---

The rest of T-20261125-e103. With core.engine_store on, analysis still writes features/{song_id}.npz beside the copy it keeps by content under artifacts/ (analysis/pipeline.py _publish_features), so every song's features are on disk twice. The old file stays for now because the flag is off by default (core.json: off until the backup and restore round trip is proved on a copy of a real library) and a flag-off read only knows the old file. cache_care already removes stored features no analysed song asks for (bce232d6). Good: once core.engine_store is the default, analysis writes only the stored copy, and one backed-up start step (behind the upgrade backup) publishes each song's old file under its key where none is there and then removes the old files, with a test on a library made with the flag off. Waits on the flag's default; nothing to do before then.
