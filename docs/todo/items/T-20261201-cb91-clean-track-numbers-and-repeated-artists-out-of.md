---
id: T-20261201-cb91
title: Clean track numbers and repeated artists out of imported song titles
area: library
status: done
priority: normal
who: claude
created: 2026-12-01
source: Lucy after-this-song investigation, 2026-12-01
commit: 13952542
---

Device-imported songs can carry a title like '019 - Tiesto - Beautiful Places' (track number and artist inside the title, from the file's own tag or its filename). Lucy reads these titles aloud and they look wrong in every list. Good: the importer strips a leading track number and a repeated artist from a tagged title the way catalogue_link.clean_leading_track and title_and_artist already do for uploads, and a one-time fill-only style backfill corrects existing rows without undoing a title the person edited.

2026-12-06: tidy_title in storage/catalogue_link.py used by local_media.store.register_songs and named(); tidyTitle in web/src/media/importer.ts displayNames; migration lb1201tidy01 backfills existing local_songs. tests/test_tidy_imported_titles.py, tests/test_migration_heads.py, web/src/media/fingerprints.test.ts pass.
