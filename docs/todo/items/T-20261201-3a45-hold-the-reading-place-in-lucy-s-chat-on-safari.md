---
id: T-20261201-3a45
title: Hold the reading place in Lucy's chat on Safari before 27
area: lucy
status: done
priority: later
who: claude
created: 2026-12-01
source: Chat scroll research, 2026-12-01
commit: e01b92d6
---

web/src/views/chatScroll.ts relies on the browser's own scroll anchoring to hold your place while you read above and a card higher up changes height. Safari and iOS Safari only have overflow-anchor from version 27 (caniuse), so on older iPhones a step card opening above the reading point can shift the text. Good: in reading mode, note a visible part's top before a change and add the difference to scrollTop after it (as use-stick-to-bottom does), only where CSS.supports('overflow-anchor: auto') is false.

2026-12-06: lane lucy: chatScroll.ts holds the reading place itself where CSS.supports('overflow-anchor: auto') is false: it notes the first visible part's top and scrolls by the difference after a change, in reading mode and never under a finger. chatScroll.test.tsx has two new tests (17 pass); Lucy.test.tsx passes; tsc -b clean. A real Safari 26 check is not possible on this machine.
