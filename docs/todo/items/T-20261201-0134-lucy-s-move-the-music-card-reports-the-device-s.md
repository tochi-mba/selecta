---
id: T-20261201-0134
title: Lucy's move-the-music card reports the device's own answer
area: lucy
status: done
priority: normal
who: claude
created: 2026-12-01
source: feat/lucy-actions-web (web lane of docs/engineering/lucy-actions.md)
commit: 25ce160b
---

playback.moveTo reports applied once the target device has been asked (usePlayOn().ask with move), not once it answered starting: the device's answer arrives later as playback.start_answer. A device that declines or needs a tap leaves the card saying it was asked. Good: the move waits (bounded) for the start answer and reports declined, needs a tap or no answer to /done in the same words the speaker picker uses (devices/playOn.ts askWords).

2026-12-06: lane lucy: useLucyMoves waits for the asked device's answer (usePlayOn().state) within the card's 15 seconds and reports applied for starting or taken over, failed in askWords for declined, needs a tap, needs its music folder or no answer. runOnPage.test.tsx rewritten around the answers (7 pass); tsc -b clean; docs/engineering/lucy-actions-contract.md updated.
