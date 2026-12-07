---
id: T-20261206-7473
title: Remove recoveringSpeaker.ts, unused since the legacy Cloud player was retired
area: devices
status: open
priority: later
who: claude
created: 2026-12-06
source: T-20261130-e0ff check, 2026-12-06
commit:
---

web/src/cloud/recoveringSpeaker.ts (AV-0419-05, flag cloud.single_audio_owner) wraps audioSpeaker for the retired one-element Cloud player; since 18062085 nothing calls it outside its own test (apaCloudRecovery.test.tsx). Either remove it with its test and its flag text, or use it for the venue zone speaker (useZoneSpeaker.ts), which has no media-failure recovery. Good looks like: no unused speaker module, and a zone speaker whose file fails moves on and says so.
