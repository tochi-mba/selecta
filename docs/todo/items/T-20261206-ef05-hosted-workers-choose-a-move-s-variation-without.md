---
id: T-20261206-ef05
title: Hosted workers choose a move's variation without the account's ratings
area: library
status: open
priority: normal
who: claude
created: 2026-12-06
source: to-do clear, lane planner, 2026-12-06
commit:
---

T-20261204-9482 taught the memory Good and Bad per variation (a seam record's variations) and the chooser leans by them inside SeamMemory.tasting: the Desktop render loop (seams.py) and the account planner (cloud_brain/planning.py pool, scripts sent to a device, the mix order) set it. A hosted worker (workers/engine_core.core_seam) has no memory, so a hosted seam still plays the variation the pair's facts pick. Passing the taste in the job changes its hash (engine_core.hash_part reads the mix context), so every hosted seam of a move re-renders whenever that move's variation taste changes. Good: hosted seams lean the same way at a render cost the owner accepts, for example only the names of the move's disliked variations in the job, so a key changes only when a variation turns disliked or back.
