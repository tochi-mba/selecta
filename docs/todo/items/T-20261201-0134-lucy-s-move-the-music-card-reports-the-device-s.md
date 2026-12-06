---
id: T-20261201-0134
title: Lucy's move-the-music card reports the device's own answer
area: lucy
status: doing
priority: normal
who: claude
created: 2026-12-01
source: feat/lucy-actions-web (web lane of docs/engineering/lucy-actions.md)
commit:
---

playback.moveTo reports applied once the target device has been asked (usePlayOn().ask with move), not once it answered starting: the device's answer arrives later as playback.start_answer. A device that declines or needs a tap leaves the card saying it was asked. Good: the move waits (bounded) for the start answer and reports declined, needs a tap or no answer to /done in the same words the speaker picker uses (devices/playOn.ts askWords).
