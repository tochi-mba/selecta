---
id: T-20261125-fc01
title: Sort and filter the Library by album and year
area: library
status: done
priority: normal
who: claude
created: 2026-11-25
source: Feel build, 2026-11-25
commit: 5bc45162
---

Plan 3.6 says album and year become available to sort and filter by. The browser catalogue (cloud/deviceMusicRequest.ts CatalogueSong) has album but no year; the local server's /library has neither as a sort. Needs year in the catalogue rows, album and year sorts in libraryPage and the local server, LibrarySong fields in api.ts, and a SELECTA_FLAGS flag before the Sort menus in views/Library.tsx offer them.

2026-12-06: Code in d429d9d2 (lead's wip commit), finished in 5bc45162. Flag library.album_year (library.json, default on). Sorts album and year in api_common.SORTS + routes/library.py (rows carry album, year) and deviceMusicRequest.libraryPage/albumYearSorter; Library.tsx Sort menu gated; LibraryRow shows album and year. web/src/cloud/libraryAlbumYear.test.ts and tests/test_api_contracts.py -k 'sort or album' pass. docs/flags.md left for the lead.
