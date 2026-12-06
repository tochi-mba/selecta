---
id: T-20261201-5d60
title: Lucy actions: Undo for playback.moveTo (move the music back)
area: lucy
status: doing
priority: normal
who: claude
created: 2026-12-01
source: feat/lucy-actions-server (docs/engineering/lucy-actions.md, Part B)
commit:
---

playback.moveTo runs on the page (run_on_page, start-ask with move) and has no Undo; the design asks for 'move back'. Good: Undo answers a run_on_page to the previous speaker (kept in the action's undo data) and the web card carries it out, agreed in docs/engineering/lucy-actions-contract.md first.
