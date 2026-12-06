---
id: T-20261130-ba88
title: Confirm the staging API's memory on Linux during a large upload
area: infra
status: open
priority: normal
who: either
created: 2026-11-30
source: perf sweep 2026-11-30 (branch perf/sweep)
commit:
---

The staging API is one uvicorn process on a 512 MB starter instance with a 40-thread pool. After the sweep it imports at 121 MB (Windows) and runs at most 3 upload check children of 43 to 50 MB each, so uploads should fit, but none of this was measured on the Linux image: glibc keeps a memory arena per thread and RSS can grow well past what Python holds. Two things only the owner can do or approve: (1) watch the instance's memory graph in Render during the next large upload and note the peak; (2) if it still climbs, set MALLOC_ARENA_MAX=2 on selecta-api-staging (an environment setting, no code) or lower SELECTA_UPLOAD_CHECKS_AT_ONCE to 2. Good looks like: a 2,000 song upload with no restart and a recorded peak.

2026-12-06: Triage 2026-12-06: Claude can run the large staging upload and read Render's memory graph; the owner is only needed if Render asks for a login.
