---
id: T-20261204-4a46
title: The live fallback plays no kill-slam, duck or tone curves
area: library
status: open
priority: high
who: claude
created: 2026-12-04
source: PR #231 (DJ craft) agent findings
commit:
---

seamScript.ts (the live seam schedule) ignores low/gain curves from planner.drop_lift, render.low_duck and render.tone_match, and the device's own choice path (seamProvider) and accountSeams.playAsPlanned skip the finishing passes. Good: a seam that falls back to live play keeps these curves, or says plainly it plays without them.
