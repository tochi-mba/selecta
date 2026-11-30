---
id: T-20261130-83ed
title: Phone check: background play, lock-screen controls and transitions with the screen locked
area: devices
status: open
priority: high
who: owner
created: 2026-11-30
source: feat/background-play (devices.background_play)
commit:
---

On a real iPhone (Safari and the home-screen app, iOS 17.5 or later) and an Android phone (Chrome): start a mix on the phone, lock it, and confirm (1) the music keeps playing across at least two transitions, (2) the lock screen / notification shade shows SelectaDJ with title, artist, artwork, a moving seek bar, and play, pause, next, previous work from there, (3) pause and play from a laptop remote reach the locked phone, and a press the phone cannot carry out says why on the laptop, (4) the laptop never says the phone is offline while it plays, (5) unlocking does not show Back online. Also check a phone call pauses the mix and that other apps' music stops when SelectaDJ plays. If iPhone background play works, relax the IOS_KEEP_SCREEN_ON warning and is_poor_speaker in src/selecta/playback/devices.py and the comment in web/src/devices/wakeLock.ts (separate item).
