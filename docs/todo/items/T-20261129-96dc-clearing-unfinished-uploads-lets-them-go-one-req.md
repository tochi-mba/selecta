---
id: T-20261129-96dc
title: Clearing unfinished uploads lets them go one request each
area: storage
status: doing
priority: later
who: claude
created: 2026-11-29
source: Upload music page rebuild (cloud.upload_page)
commit:
---

Clear them on Upload music sends DELETE /api/uploads/{id} for each upload, four at a time. It works and leaves the rest listed if the tab closes, but several hundred take a while. Good: one tenant-checked route that lets a list of uploads go, behind cloud.upload_page, if staging shows the wait matters.
