---
id: T-20261204-9482
title: Ratings are learned per move, not per variation
area: library
status: done
priority: normal
who: claude
created: 2026-12-04
source: PR #234 (move variations), docs/research/move-variations.md
commit: e594be19
---

SeamMemory.move_factor learns from the owner's Good and Bad clicks per move only, so a variation the owner dislikes (say a dragged backspin) drags down every backspin, and a liked one lifts all. Good: ratings are kept per move and variation name (meta.variations), and the planner leans away from a disliked variation before it leans away from the move.

2026-12-06: Seam records name their variations (Desktop seam.json, the hosted worker's record via engine_handlers settings and record_worker_seam, a device report's optional variation). SeamMemory keeps Good and Bad by (move, variation name); a rating of a named variation counts VARIATION_SHARE (half) toward its move. Inside SeamMemory.tasting the chooser (variations.compose) weighs every combination and leans away from what set a disliked variation apart (TASTE_EVIDENCE 1.0 per unit of log taste): on a pair whose facts call hard for a dragged spin, two Bads drop the gentle throw and five give today's spin; with only a voice, one Bad is enough. Set by the Desktop render loop and the account planner. Hosted workers: T-20261206-ef05. Tests: tests/test_variation_taste.py, tests/test_cloud_brain_seams.py, web seamReports and egress tests.
