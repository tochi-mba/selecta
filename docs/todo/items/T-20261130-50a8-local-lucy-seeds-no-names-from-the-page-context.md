---
id: T-20261130-50a8
title: Local Lucy seeds no names from the page context
area: local-app
status: done
priority: later
who: claude
created: 2026-11-30
source: PR #210 phase 4
commit: 7953ea18
---

The local turn route takes the typed page context and uses its expected revision, but local Lucy seeds no names from it (Cloud seeds $playing, $nextSeam, $selected, $selectedSeam, $taste). Good looks like: local Lucy's runtime is seeded from the local library and queue the same way, every id checked against the library.

2026-11-30: local_seeds (flag lucy.local_seeds): $playing, $selected and $selectedSeam from the page, each checked against the library and read fresh each turn; tests/test_lucy_page_jobs.py::test_local_seeds_are_the_librarys_own_songs_only
