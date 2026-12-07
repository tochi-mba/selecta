---
id: T-20261206-bec7
title: Remote asks the speaker to check its folder for new music (ADR-0475 G2 63)
area: devices
status: open
priority: normal
who: claude
created: 2026-12-06
source: split from T-20261125-f25b, 2026-12-06
commit:
---

A browser can rescan a remembered folder only while it still has read permission, and asking again needs a press on that device. Needs a delivered ask from the remote (a speaker command or a playback event), the speaker checking queryPermission on its folder handle and rescanning when granted, a progress report back to the session, and on the remote a line saying the speaker needs a press there when permission has lapsed. Good looks like: a phone presses Check for new music and the laptop's new songs appear in Up next choices without anyone touching the laptop, when it still has permission.
