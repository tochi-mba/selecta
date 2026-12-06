---
id: T-20261126-138b
title: Unfinished uploads keeps listing files skipped as duplicates
area: storage
status: done
priority: normal
who: claude
created: 2026-11-26
source: T-20261125-3d9f, split when its overflow was fixed
commit: af01b2b1
---

Add music's Unfinished uploads keeps listing files that were skipped as duplicates and are already in the Library (seen in the cloud library walkthrough, 2026-11-25). Good looks like: a session the member skipped, or that matched a copy already stored, is cancelled on the server and leaves the list; only uploads that can still be carried on are listed.

2026-12-06: accepting a song ends the other planned or uploading sessions of the same file in the workspace (uploads._end_superseded, aborted with This file is already in your library.), so Unfinished uploads no longer lists them; a later plan marks the file duplicate_of. Test in tests/test_cloud_upload_plan_batch.py passed.
