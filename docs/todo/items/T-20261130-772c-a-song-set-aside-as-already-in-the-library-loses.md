---
id: T-20261130-772c
title: A song set aside as already in the library loses its device copy on reload
area: storage
status: open
priority: later
who: claude
created: 2026-11-30
source: feat/upload-resume (cloud.upload_resume)
commit:
---



A song the library already had, set aside while the member had not chosen skip or keep copies, is restored after a reload as already there, so its device copy is removed then; choosing Upload a copy anyway afterwards asks for it to be chosen again (answerDuplicates marks it waiting for its file). Good: a held song keeps its copy across a reload and comes back with it.
