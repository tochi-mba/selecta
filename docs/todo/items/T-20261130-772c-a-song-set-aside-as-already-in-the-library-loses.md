---
id: T-20261130-772c
title: A song set aside as already in the library loses its device copy on reload
area: storage
status: done
priority: later
who: claude
created: 2026-11-30
source: feat/upload-resume (cloud.upload_resume)
commit: edf3c44a
---

A song the library already had, set aside while the member had not chosen skip or keep copies, is restored after a reload as already there, so its device copy is removed then; choosing Upload a copy anyway afterwards asks for it to be chosen again (answerDuplicates marks it waiting for its file). Good: a held song keeps its copy across a reload and comes back with it.

2026-12-06: restoreKept (uploadKeep.ts) reads and keeps the device copy of a song held as already in the library, so Upload a copy anyway after a reload uses it without asking for the file. New test in web uploadResume.test.ts passed (fails without the fix).
