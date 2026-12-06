---
id: T-20261201-5d60
title: Lucy actions: Undo for playback.moveTo (move the music back)
area: lucy
status: done
priority: normal
who: claude
created: 2026-12-01
source: feat/lucy-actions-server (docs/engineering/lucy-actions.md, Part B)
commit: a842193b
---

playback.moveTo runs on the page (run_on_page, start-ask with move) and has no Undo; the design asks for 'move back'. Good: Undo answers a run_on_page to the previous speaker (kept in the action's undo data) and the web card carries it out, agreed in docs/engineering/lucy-actions-contract.md first.

2026-12-06: lane lucy: move_to keeps the previous speaker as undo data; UNDO playback.moveTo answers a run_on_page move back (args.undo); /done applied makes it undone, failed leaves it applied with the reason; LucyActionCard runs the move back after Undo. Contract doc updated. New tests in test_lucy_cloud_actions_rooms.py (SQLite and PostgreSQL) and LucyActionCard.test.tsx pass; tsc -b clean.
