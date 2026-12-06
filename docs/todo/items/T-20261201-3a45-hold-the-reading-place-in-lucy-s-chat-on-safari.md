---
id: T-20261201-3a45
title: Hold the reading place in Lucy's chat on Safari before 27
area: lucy
status: doing
priority: later
who: claude
created: 2026-12-01
source: Chat scroll research, 2026-12-01
commit:
---

web/src/views/chatScroll.ts relies on the browser's own scroll anchoring to hold your place while you read above and a card higher up changes height. Safari and iOS Safari only have overflow-anchor from version 27 (caniuse), so on older iPhones a step card opening above the reading point can shift the text. Good: in reading mode, note a visible part's top before a change and add the difference to scrollTop after it (as use-stick-to-bottom does), only where CSS.supports('overflow-anchor: auto') is false.
