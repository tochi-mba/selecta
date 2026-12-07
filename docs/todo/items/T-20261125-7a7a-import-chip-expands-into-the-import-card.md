---
id: T-20261125-7a7a
title: Import chip expands into the import card
area: library
status: done
priority: later
who: claude
created: 2026-11-25
source: Feel build, 2026-11-25
commit: b09a0e07
---

Plan 3.2 'Banners': the import chip's See progress should carry the chip into the import card on More > This device as a shared element (navigate with share, a data-vt name on both ends). The chip already rolls its real count and fills a real bar (web/src/cloud/ImportChip.tsx); the destination card is in cloud/ImportStatus.tsx, outside the shell worker's files.

2026-12-06: ImportChip passes its element to onView; CloudShellNotices.openImportCard navigates with share [[chip, import-card]]; ConnectMusic .lw-import has data-vt=import-card; feel-scene.css maps it; SHARED_NAMES lists it. web/src/cloud/importChipTravel.test.tsx, ImportStatus.test.tsx, css-ownership, motion-tokens, gp-0257-motion pass; tsc clean.
