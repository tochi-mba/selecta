---
id: T-20261130-1e0a
title: A folder chosen with Chrome's picker does not say how many files were left out
area: storage
status: done
priority: later
who: claude
created: 2026-11-30
source: feat/background-upload (cloud.upload_keeps_going)
commit: f1728488
---

A folder chosen with Chrome's own folder picker (kept so it can be read after a reload) reads only the music in it, so the page no longer says how many other files were left out, as the plain folder picker does. Good: the walk counts what it skipped and the page says it the same way.

2026-12-06: walk() in uploadHandles.ts counts files it passes over as not music (unread); pickFolder, pickFiles and handlesFromDrop return { chosen, skipped } and the page adds skipped to the left-out count, so it says N files were left out as the plain picker does, even for a folder with no music. New tests in UploadPage.test.tsx (fail without the fix) and uploadResume.test.ts passed.
