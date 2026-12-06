---
id: T-20261130-a76c
title: Upload plan and complete repeat quota reads per file and hash each file twice
area: storage
status: done
priority: normal
who: claude
created: 2026-11-30
source: perf sweep 2026-11-30 (branch perf/sweep)
commit: af01b2b1
---

Measured on SQLite without the account middleware: POST /api/uploads/plan for 5 files runs 57 statements (about 11 a file: quota_state read twice, reservation read and insert, quota update, two session updates, a savepoint each), POST complete 34, POST parts 8. Completion also reads the staged file three times in the API process (hash while downloading, file_sha256 again in probe_in_sandbox, audio_id_of) before the child decodes it. For 2,000 songs that is about 23,000 plan statements. Good looks like: the batch reserves quota once and inserts sessions together, and completion reuses the download's hash and size instead of hashing again.

2026-12-06: plan_batch reads duplicates in one query, reserves the whole batch under one quota lock (usage/quota.py reserve_many) and inserts sessions in one executemany; completion passes its known size and sha256 to the sandbox so the file is hashed once. Statements per plan: 11 for 5 files and the same for 200 (was 55 for 5). tests/test_cloud_upload_plan_batch.py and the upload test files passed (PostgreSQL halves skipped locally, CI runs them).
