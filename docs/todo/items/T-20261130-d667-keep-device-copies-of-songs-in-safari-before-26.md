---
id: T-20261130-d667
title: Keep device copies of songs in Safari before 26
area: storage
status: open
priority: normal
who: claude
created: 2026-11-30
source: feat/upload-resume (cloud.upload_resume)
commit:
---



Safari only lets a page write its private file storage from a worker before version 26 (createSyncAccessHandle, Safari 15.2 and later; createWritable arrived in Safari 26), so uploadCopies.ts keeps no copies there and a reload asks for the songs again, as before. Good: a small module worker receives each File and writes it with a sync access handle, behind the same CopyStore, so iOS 18 and macOS Safari 18 carry on after a reload too.
