---
id: T-20261125-5f3d
title: Cloud-library mixes should play as parts arrive and keep a rating memory
area: storage
status: blocked
priority: normal
who: claude
created: 2026-11-25
source: ADR-0479 and the owner's plan approval, 2026-11-25
commit:
---

The hosted card enables Play only when every part is ready, and the server starts each seam with no ratings and no count of moves already used (docs/engineering/cloud-library-walkthrough.md, section 4). Good looks like: play starts when the first transition is ready, and the server uses seam memory and move variety as Desktop does. ADR-0479 phase 6.

2026-12-06: Waits on T-20261204-5237 (planner.mix_variety renders a hosted mix's hand-offs one after another), still open on 2026-12-06: playing as parts arrive and the server's move variety both depend on how that settles the order hosted hand-offs render in. Not started by the storage lane of the to-do clear.

2026-12-06: Library lane checked again: T-20261204-5237 is still open, so this stays blocked on it (how hosted hand-offs render in order decides both playing as parts arrive and the server's move variety).
