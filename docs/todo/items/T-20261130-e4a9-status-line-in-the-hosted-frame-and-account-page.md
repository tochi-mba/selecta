---
id: T-20261130-e4a9
title: Status line in the hosted frame and account pages
area: shell
status: dropped
priority: later
who: claude
created: 2026-11-30
source: feat/speaker-switch (devices.speaker_picker, cloud.status_line)
commit:
---

cloud.status_line moves notices out of the page only in the local-first shell (CloudShell). The hosted frame and account pages still stack full-width notices above the page title. Use the same line and top-bar chips there.

2026-12-06: Stale, found in the 6 Dec to-do check: c1c56d7b removed the hosted frame; account places now render inside CloudShell with the status line (web/src/cloud/CloudSignedIn.tsx:211-222).
