---
id: T-20261130-d2d9
title: Play on: show each device's kind
area: devices
status: open
priority: later
who: claude
created: 2026-11-30
source: feat/speaker-switch (devices.speaker_picker, cloud.status_line)
commit:
---

GET /api/local-media/holdings has no device kind, so Play on draws a speaker mark for every other device and a phone, tablet or computer mark only for this one. Add kind (already stored on playback_devices) to the holdings answer, behind devices.speaker_picker, with a test, and draw each device's own mark.
