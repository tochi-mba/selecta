---
id: T-20261129-911d
title: The member's storage-mode routes have no PostgreSQL test
area: storage
status: doing
priority: high
who: claude
created: 2026-11-29
source: CI green lane, 2026-11-29 (fix/ci-green)
commit:
---

tests/test_phase3_storage_mode.py builds its own SQLite database, so PUT /api/account/music-storage and the migration lease routes never run under PostgreSQL's row-level security. Two faults only PostgreSQL shows were found in that code on 2026-11-29: the console's switch wrote the storage-mode rows in a transaction that named no workspace, and switch_mode passed the event's topic and workspace the wrong way round (both fixed on fix/ci-green). Good: the storage-mode tests take the cloud_engine fixture, so they run on both databases in CI, with a case for each route that writes workspace_storage_migrations or workspace_storage_migration_items.
