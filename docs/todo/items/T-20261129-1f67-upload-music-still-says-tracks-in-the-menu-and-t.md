---
id: T-20261129-1f67
title: Upload music still says tracks in the menu and the flag words
area: storage
status: doing
priority: normal
who: claude
created: 2026-11-29
source: Upload music page rebuild (cloud.upload_page)
commit:
---

web/src/shell/manifest.ts describes the uploads place as 'Upload tracks to your cloud library' and cloud.uploads lists the words 'Upload tracks' (src/selecta/flags/cloud.json). The product says songs. Good: both say songs, with the flag sweep's word list updated to match.

2026-12-06: Triage 2026-12-06: mostly done: web/src/shell/manifest.ts:75 and cloud.json's words now say songs (85ea484c). Left: web/e2e-cloud/flags.cloud.ts:468 still looks for a button named Upload tracks.
