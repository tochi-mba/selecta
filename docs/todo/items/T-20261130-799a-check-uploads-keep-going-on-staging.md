---
id: T-20261130-799a
title: Check uploads keep going on staging
area: storage
status: open
priority: high
who: claude
created: 2026-11-30
source: feat/background-upload (cloud.upload_keeps_going)
commit:
---

Uploads keep going was built and checked in the harness and unit tests only; nothing ran against real storage. Good: on staging in Chrome, a reload mid-run carries on by itself; closing and reopening the tab offers Carry on with one browser prompt; a second tab shows the first tab's progress, takes the list over with Use this tab instead, and takes it by itself when the first tab closes; in Firefox a reload asks for the same songs again and choosing the folder carries each song on; the service restarting mid-run is waited out with no song marked as needing attention.
