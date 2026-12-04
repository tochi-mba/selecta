---
id: T-20261204-f1f5
title: Live fallback plays standard moves, not the pair's variation
area: devices
status: open
priority: normal
who: claude
created: 2026-12-04
source: PR #234 (move variations), docs/research/move-variations.md
commit:
---

The live Web Audio fallback (web/src/dsp/seamScript.ts, seamMoves.ts), which plays when a device clip is not ready in time, never reads scripts, so it always plays each move's standard shape even with a vary.* flag on. Good: the live engine plays the variation the planner chose (spin length, throw, drag, brake curve, echo time and tail, filter direction, bass trade), or the planner sends it the variation's parameters.
