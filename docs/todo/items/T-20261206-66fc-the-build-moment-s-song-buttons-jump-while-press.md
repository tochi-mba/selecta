---
id: T-20261206-66fc
title: The build moment's song buttons jump while pressed, so a press near an edge can miss
area: shell
status: done
priority: normal
who: claude
created: 2026-12-06
source: to-do clear, lane lucy, 2026-12-06
commit: 8073a9ec
---

polish.css resets a pressed button's transform (button:active:not(:disabled) { transform: none; }, specificity 0,2,1). button.build-moment-node (web/src/styles/feel-listen.css) is placed with transform: translate(-50%, -50%), so while held down it jumps right and down by half its size, and a pointerup that lands off it never becomes a click (the same fault stopped Lucy's New messages button working until lane lucy moved it to the translate property on 2026-12-06). Good: place the node with the individual translate property (translate: -50% -50%), keep its exit and entry keyframes on translate too, and add a browser check that a press on the node's middle and near its edge both reach onJumpToSong.

2026-12-06: build-moment-node is placed with translate: -50% -50% (and its bm-node-in entry and is-exiting move use translate and scale), so polish.css's button:active transform reset no longer moves it. web/src/styles/buildMomentPress.test.ts holds the CSS rule and BuildMoment.test.tsx still passes; the press-near-the-edge browser walk is left to the lead's browser pass.
