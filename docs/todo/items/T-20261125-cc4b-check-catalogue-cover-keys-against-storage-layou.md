---
id: T-20261125-cc4b
title: Check catalogue cover keys against storage layouts and lifecycle rules
area: storage
status: done
priority: normal
who: claude
created: 2026-11-25
source: Feel build, 2026-11-25 (ADR-0478 catalogue)
commit: 4910224b
---

Catalogue covers are stored in the derived bucket under catalog/v1/art/, outside the key layouts documented in the storage keys module. Good: the layout is documented, and no deletion sweep or bucket lifecycle rule can remove or orphan them by accident.

2026-12-06: The storage keys module now documents every key family: the four layouts, the shared analysis and seam keys, and catalogue covers (CATALOG_ART_PREFIX, catalog/v1/art/{art_id}/500.{ext} in the derived bucket), kept outside validate_key on purpose so no workspace store, worker, signing route or derived sweep can name one. Checked every delete path: account deletion and the derived collector are bounded to w/{workspace}/, the shared seam cache to shared/seams/, and the derived bucket's only lifecycle rule aborts unfinished multipart uploads. Eviction and export expiry deleted whatever their rows named; they now delete only the workspace's own derived files (keys.is_workspace_derived, also used by a song's deletion). tests/test_catalog_cover_keys.py 6 passed; storage keys, lifecycle, eviction, export expiry and deletion tests 209 passed on SQLite (PostgreSQL halves in CI).
