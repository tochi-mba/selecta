---
id: T-20261204-e97d
title: Vocal ride length and entry are not chosen from the pair's facts
area: library
status: open
priority: normal
who: claude
created: 2026-12-04
source: PR #234 (move variations), docs/research/move-variations.md
commit:
---

The vocal ride (move.vocal_ride) is chosen outside the planner's recipes by the word-link search, so it got no variations; its length tries 16, 12, 8 then 4 bars. Good: how long the voice rides, and how the band under it comes in, are chosen from the pair's facts like the other moves (A's line lengths, B's runway, the energy step).
