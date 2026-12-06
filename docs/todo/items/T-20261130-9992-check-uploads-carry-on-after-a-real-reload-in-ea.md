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

2026-12-06: T-20261130-d667 added device copies for Safari 15.2 to 18 through a module worker (uploadCopyWorker.ts, sync access handle). Add iOS 18 or macOS Safari 18 to this check: a reload mid-run carries on from the copies, and Web Inspector shows them in the private storage under upload-copies.
