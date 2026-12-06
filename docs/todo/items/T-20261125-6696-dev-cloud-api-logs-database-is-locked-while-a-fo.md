---
id: T-20261125-6696
title: Dev Cloud API logs database is locked while a folder is imported
area: infra
status: done
priority: normal
who: claude
created: 2026-11-25
source: Browser pass in Helium, 2026-11-25
commit: 5b8d1ed4
---

During a folder import the dev stack's API (SQLite) logged sqlite3.OperationalError database is locked on BEGIN IMMEDIATE 66 times in a few minutes, and the app showed the service is not answering banner. Two browsers were signed in at once. Good: registrations queue or retry without surfacing as an outage; confirm PostgreSQL in staging does not show the same.

2026-12-06: 2026-12-06: the banner half was already fixed (/api/status answers on the event loop and touches no database). Now a SQLite 'database is locked' answers 503 database_busy with Retry-After 5 and one log line a minute (database_busy.py), which the journalled import already retries (journalledImport.ts treats any 5xx as server, retried); /api/ready's schema read begins deferred, so it never waits for the write lock. PostgreSQL cannot raise this: it locks rows (FOR UPDATE SKIP LOCKED), never the database, so there is nothing to confirm on staging. tests/test_database_busy.py 3 passed (the readiness read returns within 5 s while a writer holds the lock).
