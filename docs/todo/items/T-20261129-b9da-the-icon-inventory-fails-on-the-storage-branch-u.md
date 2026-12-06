---
id: T-20261129-b9da
title: The icon inventory fails on the storage branch until the cloud row is merged
area: storage
status: done
priority: later
who: claude
created: 2026-11-29
source: Upload music page rebuild (cloud.upload_page)
commit: 58cbc4ef
---

src/styles/icon-geometry.test.ts fails on feat/cloud-storage-ux because cloud/QueueSources.tsx and cloud/onboarding/steps.tsx draw the cloud glyph and are not owners in docs/engineering/icon-inventory.md. The row was edited on the pull request branch, so it was left alone here. Good: after the merge the test passes; if not, add both files to the cloud row.

2026-12-06: Found settled in triage 2026-12-06: the storage branch merged long ago and docs/engineering/icon-inventory.md cloud row (line 72) names QueueSources.tsx and onboarding/steps.tsx (58cbc4ef).
