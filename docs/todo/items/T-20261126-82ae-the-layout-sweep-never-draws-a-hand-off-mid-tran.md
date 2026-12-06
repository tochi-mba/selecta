---
id: T-20261126-82ae
title: The layout sweep never draws a hand-off mid-transition
area: shell
status: done
priority: normal
who: claude
created: 2026-11-26
source: polish pass report, PR #170 (layout sweep)
commit: a93a3bd0
---

The desktop layout sweep never reaches a hand-off in the middle of a transition: the seam's first render took longer than the wait, even at 280 seconds, so it measured the pending and last-track cards instead. Good: the sweep seeds or stubs a ready seam so the mid-transition hand-off is drawn and measured at every width, without a long wait.

2026-12-06: 2026-12-06, lane ui: the states sweep now marks every transition in GET /api/mix as made and answers each clip with the first song's audio, so Listen plays into the hand-off about 9 s after Jump to the transition (measured in headless Edge at DPR 1: .handoff.active at all seven widths). The spec asserts the hand-off instead of measuring whatever card was up. The real 280 s first render is not waited for any more.
