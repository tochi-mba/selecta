---
id: T-20261130-2ef0
title: Relax the iPhone keep-the-screen-on warning once background play is confirmed on a phone
area: devices
status: open
priority: normal
who: claude
created: 2026-11-30
source: feat/background-play
commit:
---

src/selecta/playback/devices.py says 'On iPhone, keep SelectaDJ open with the screen on while it plays' and marks iPhones as poor speakers, because Web Audio stopped with the screen locked. With devices.background_play (audio session 'playback' plus the silent media track) iOS 17.5 and later should keep playing. After the owner's phone check passes, word the warning for iOS before 17.5 only (Safari's navigator.audioSession missing) or drop it, behind the flag, and update web/src/devices/wakeLock.ts's comment.
