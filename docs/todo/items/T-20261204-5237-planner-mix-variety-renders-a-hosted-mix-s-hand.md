---
id: T-20261204-5237
title: planner.mix_variety renders a hosted mix's hand-offs one after another
area: library
status: doing
priority: normal
who: claude
created: 2026-12-04
source: PR #231 (DJ craft) agent findings
commit:
---

Exports take about N-1 sequential renders with it on, and playback counts only seams it asked for (hand-offs before the first, device or live seams count nothing; pairKey lacks at; catalogue and server lengths differ), so keys can differ from the export's. Good: estimates say so and both sides count the same mix before the flag goes on.
