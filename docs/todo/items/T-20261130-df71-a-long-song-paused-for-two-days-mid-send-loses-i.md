---
id: T-20261130-df71
title: A long song paused for two days mid-send loses its upload and is sent again from the start
area: storage
status: done
priority: normal
who: claude
created: 2026-11-30
source: PR #210 upload audit 2026-11-30
commit: af01b2b1
---

storage/uploads.py extends a session (and now its storage hold) only when the last byte arrives (_settle). A song paused mid-send for more than SESSION_TTL (2 days) has its session expired by maintenance, so carrying on starts a fresh upload of the whole file (the page now does that by itself, once, instead of failing). Good: while parts are still being asked for (presign_parts via the parts route), extend the session and quota.renew its hold, so carrying on days later sends only what is missing. Check the staging bucket's lifecycle rule (staged parts removed within two days) before extending, or the parts are gone anyway.

2026-12-06: asking for parts keeps the upload session alive (uploads.keep_alive, a step of an hour, never past 7 days less an hour); infra/r2/lifecycle.tf.json staging aborts unfinished multipart after 7 days and deletes staged objects after 9. Applying the rule is T-20261206-80cc. Keep-alive tests in tests/test_cloud_upload_plan_batch.py and tests/test_cloud_r2_lifecycle.py passed.
