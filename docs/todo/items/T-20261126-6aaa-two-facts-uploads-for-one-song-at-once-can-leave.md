---
id: T-20261126-6aaa
title: Two facts uploads for one song at once can leave arrays from the losing one
area: storage
status: done
priority: later
who: claude
created: 2026-11-26
source: Cloud planning, PR #159
commit: 8626ce03
---

facts_store.save uploads the arrays before the write that applies the provenance rule. Two uploads of the same implementation for one song share a key, so if they race the stored arrays may be the earlier upload's while the row is the later one's (same implementation, seconds apart). Good: a per-attempt key recorded in the row, or the publish inside a lock on the song's analysis row.

2026-12-06: facts_store.save publishes the arrays inside the write that applies the provenance rule, behind a lock on the song (BEGIN IMMEDIATE on SQLite, pg_advisory_xact_lock on PostgreSQL). tests/test_cloud_brain_facts.py (a second upload let in midway through the first's publish; row and arrays now the same upload's; the old order failed it) passed; the PostgreSQL half runs in CI.
