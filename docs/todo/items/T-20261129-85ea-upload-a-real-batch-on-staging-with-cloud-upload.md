---
id: T-20261129-85ea
title: Upload a real batch on staging with cloud.upload_page on
area: storage
status: open
priority: high
who: either
created: 2026-11-29
source: Upload music page rebuild (cloud.upload_page)
commit:
---

The new page sends each piece of a song through XMLHttpRequest (web/src/cloud/uploadPage/uploadTransport.ts) so it can show bytes moving. It was only looked at against an invented API (cloud-harness.html?page=upload). Good: on staging, upload about 40 songs including a FLAC over 16 MB, leave the page mid-run, stop and carry on, and choose the 32 unfinished files again; every piece is accepted by storage and the bar moves smoothly. If storage refuses the request, set UPLOAD_TUNING.put to the fetch fallback.
