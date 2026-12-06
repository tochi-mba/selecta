---
id: T-20261130-d667
title: Keep device copies of songs in Safari before 26
area: storage
status: done
priority: normal
who: claude
created: 2026-11-30
source: feat/upload-resume (cloud.upload_resume)
commit: 843cd2fc
---

Safari only lets a page write its private file storage from a worker before version 26 (createSyncAccessHandle, Safari 15.2 and later; createWritable arrived in Safari 26), so uploadCopies.ts keeps no copies there and a reload asks for the songs again, as before. Good: a small module worker receives each File and writes it with a sync access handle, behind the same CopyStore, so iOS 18 and macOS Safari 18 carry on after a reload too.

2026-12-06: Where the page has private storage but no createWritable (Safari 15.2 to 18), uploadCopies.ts writes each copy through a module worker (uploadCopyWorker.ts) with createSyncAccessHandle, a piece at a time, stops heard between pieces; NotSupportedError or a worker that will not start turns the route off for the visit. New web uploadCopyWorker.test.ts (worker code against an in-memory private file system, and the page route through a stand-in worker) and uploadResume.test.ts passed. Real-device check added to T-20261130-9992.
