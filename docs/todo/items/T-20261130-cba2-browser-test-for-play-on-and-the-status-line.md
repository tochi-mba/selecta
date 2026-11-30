---
id: T-20261130-cba2
title: Browser test for Play on and the status line
area: devices
status: open
priority: normal
who: claude
created: 2026-11-30
source: feat/speaker-switch (devices.speaker_picker, cloud.status_line)
commit:
---

No browser test drives Play on or the status line yet. Add to web/e2e-cloud/devices.cloud.ts: two signed-in pages, open Play on from the mini player, move, see the notice with Move back, and assert the page's first heading does not move when a notice appears (cloud.status_line).
