---
id: T-20261204-2353
title: Mashups may rarely be found on a real library
area: library
status: open
priority: normal
who: claude
created: 2026-12-04
source: PR #231 (DJ craft) agent findings
commit:
---

The Camelot FARKEYS gate and family-length filters may starve move.mashup. Good: measure how often it is offered on the owner's library before turning it on.

2026-12-06: Measured 2026-12-06 on a copy of the owner's library (90 analysed songs, 8,010 ordered pairs; move.mashup and stems bound on, smart routing on, today's gates: tempo 0.045, keys 5, grid 0.8). The funnel: 6,642 pairs share a beat grid and metre; 1,191 of those are within 5.5% folded tempo; 1,111 have a full grid (rides are 16 or 32 bars, past the 8 a moderate grid allows); 1,108 have a family length of 16 or 32; 709 are closer than FAR_KEYS; 501 have a cue pair whose ride lands on a hook of B; 54 pass the mashup plan (stretch, stem windows, beat weight, two interaction checks), and all 54 are offered (0.7% of pairs). Each gate alone stops: tempo 6,566, keys 2,620, full grid 1,848, beat grid and metre 1,368, family lengths 26. Lifting one gate: without the key gate 89 pairs are offered (+35), without the family lengths 58 (+4), both 94. So tempo is the real limit and the key-label gate the one that costs most among the gates a mashup could do without (it moves A's voice by roughness, not by key label); the family lengths barely matter. move.mashup stays off. Script: scratchpad e533/mashup_count.py (not kept in the repo).
