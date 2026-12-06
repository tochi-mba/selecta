---
id: T-20261201-ef71
title: Lucy actions: Undo for room.requests (take back an answered guest request)
area: lucy
status: done
priority: normal
who: claude
created: 2026-12-01
source: feat/lucy-actions-server (docs/engineering/lucy-actions.md, Part B)
commit: adcac2c7
---

The room.requests action (requests.answer) has no Undo: the Rooms service has no inverse of approve or pass, so the card says it can't be taken back. Good: an inverse in rooms.requesting that the card's Undo calls, then add it to cloud_actions_run.UNDO.

2026-12-06: rooms.requesting.take_back is the inverse of approve and pass; room.requests keeps each answered request and its prior status as undo data and UNDO['room.requests'] puts them back (d7d8cb35 held the WIP).
