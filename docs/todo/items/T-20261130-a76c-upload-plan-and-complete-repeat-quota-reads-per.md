---
id: T-20261130-a76c
title: Upload plan and complete repeat quota reads per file and hash each file twice
area: storage
status: doing
priority: normal
who: claude
created: 2026-11-30
source: perf sweep 2026-11-30 (branch perf/sweep)
commit:
---

Measured on SQLite without the account middleware: POST /api/uploads/plan for 5 files runs 57 statements (about 11 a file: quota_state read twice, reservation read and insert, quota update, two session updates, a savepoint each), POST complete 34, POST parts 8. Completion also reads the staged file three times in the API process (hash while downloading, file_sha256 again in probe_in_sandbox, audio_id_of) before the child decodes it. For 2,000 songs that is about 23,000 plan statements. Good looks like: the batch reserves quota once and inserts sessions together, and completion reuses the download's hash and size instead of hashing again.
