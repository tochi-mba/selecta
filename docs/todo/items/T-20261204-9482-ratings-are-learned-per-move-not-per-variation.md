---
id: T-20261204-9482
title: Ratings are learned per move, not per variation
area: library
status: doing
priority: normal
who: claude
created: 2026-12-04
source: PR #234 (move variations), docs/research/move-variations.md
commit:
---

SeamMemory.move_factor learns from the owner's Good and Bad clicks per move only, so a variation the owner dislikes (say a dragged backspin) drags down every backspin, and a liked one lifts all. Good: ratings are kept per move and variation name (meta.variations), and the planner leans away from a disliked variation before it leans away from the move.
