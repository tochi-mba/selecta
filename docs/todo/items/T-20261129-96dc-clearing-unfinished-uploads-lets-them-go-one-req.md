---
id: T-20261129-96dc
title: Clearing unfinished uploads lets them go one request each
area: storage
status: done
priority: later
who: claude
created: 2026-11-29
source: Upload music page rebuild (cloud.upload_page)
commit: 98c7118c
---

Clear them on Upload music sends DELETE /api/uploads/{id} for each upload, four at a time. It works and leaves the rest listed if the tab closes, but several hundred take a while. Good: one tenant-checked route that lets a list of uploads go, behind cloud.upload_page, if staging shows the wait matters.

2026-12-06: Clear them on Upload music now lets unfinished uploads go fifty to a request: POST /api/uploads/clear (storage.clear_uploads_together, cloud_shell.json) ends each as its own DELETE would, in its own transaction, and answers only the ones let go; the page sends two at a time and falls back to one each when a request fails. tests/test_cloud_upload_clear.py (3 passed on sqlite) and UploadPage.test.tsx (19 passed). How long several hundred take on staging, before and after, is still to be measured there.
