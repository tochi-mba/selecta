---
id: T-20261130-9992
title: Check uploads carry on after a real reload in each browser and on phones
area: storage
status: open
priority: high
who: either
created: 2026-11-30
source: feat/upload-resume (cloud.upload_resume)
commit:
---



Uploads carry on after a reload was checked with unit tests and the harness only (a stand-in browser OK and an in-memory device). Good, on staging: Chrome or Edge desktop, a reload mid-run carries on by itself with no prompt; with every tab closed and reopened, one Carry on uploading N songs press shows Chrome's one prompt and every song carries on; refusing it leaves the button, not choose-again. iOS Safari 26 and Firefox: songs chosen with the plain picker show no reload note when there is room, a reload mid-run carries on by itself from the device copies, and Web Inspector shows the copies leave the private storage as each upload is accepted. Android Chrome: songs picked with its file picker carry on after a reload, from the copy if the kept handle is not allowed. Each song's network log after a reload starts at the next part, not part 1.
