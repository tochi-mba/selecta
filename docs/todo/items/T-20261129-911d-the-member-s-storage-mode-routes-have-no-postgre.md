---
id: T-20261129-911d
title: The member's storage-mode routes have no PostgreSQL test
area: storage
status: done
priority: high
who: claude
created: 2026-11-29
source: CI green lane, 2026-11-29 (fix/ci-green)
commit: e2197807
---

tests/test_phase3_storage_mode.py builds its own SQLite database, so PUT /api/account/music-storage and the migration lease routes never run under PostgreSQL's row-level security. Two faults only PostgreSQL shows were found in that code on 2026-11-29: the console's switch wrote the storage-mode rows in a transaction that named no workspace, and switch_mode passed the event's topic and workspace the wrong way round (both fixed on fix/ci-green). Good: the storage-mode tests take the cloud_engine fixture, so they run on both databases in CI, with a case for each route that writes workspace_storage_migrations or workspace_storage_migration_items.

2026-12-06: tests/test_phase3_storage_mode.py takes cloud_engine (SQLite here, PostgreSQL in CI) and has a case for PUT /api/account/music-storage and for the migration lease and item routes, reading the rows back inside the workspace's transaction. Found and fixed: the one-step switch with rights_wording_sha256 called personal_rights.record with arguments it does not take (500); the new test fails without the fix. SQLite half passed locally; the PostgreSQL half runs in CI.
