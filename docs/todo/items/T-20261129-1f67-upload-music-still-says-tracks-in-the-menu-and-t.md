---
id: T-20261129-1f67
title: Upload music still says tracks in the menu and the flag words
area: storage
status: done
priority: normal
who: claude
created: 2026-11-29
source: Upload music page rebuild (cloud.upload_page)
commit: 12c2ce8d
---

web/src/shell/manifest.ts describes the uploads place as 'Upload tracks to your cloud library' and cloud.uploads lists the words 'Upload tracks' (src/selecta/flags/cloud.json). The product says songs. Good: both say songs, with the flag sweep's word list updated to match.

2026-12-06: Triage 2026-12-06: mostly done: web/src/shell/manifest.ts:75 and cloud.json's words now say songs (85ea484c). Left: web/e2e-cloud/flags.cloud.ts:468 still looks for a button named Upload tracks.

2026-12-06: The last four spec lines that named Upload tracks (web/e2e-cloud/flags.cloud.ts:390, 419, 468 and local-first-shell.cloud.ts:35) now look for Upload songs; nothing in web, src, tests or docs/flags.md says Upload tracks any more. tsc -b passed. Not run in a browser (no Playwright locally): the flags.cloud.ts cases around 390 and 468 still walk the retired Cloud workspace rail, which T-20261129-ff64 moves to the one shell, so Cloud E2E confirms them once that lands.
