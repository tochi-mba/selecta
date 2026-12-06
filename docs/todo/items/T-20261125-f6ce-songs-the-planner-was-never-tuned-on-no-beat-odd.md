---
id: T-20261125-f6ce
title: Songs the planner was never tuned on: no beat, odd metre, very short, very long
area: library
status: done
priority: normal
who: claude
created: 2026-11-25
source: One brain edge-case pass, 2026-11-25 (ADR-0479)
commit: be769722
---

Skits and interludes under 30 seconds, ambient and spoken tracks with no beat, 3/4 and 6/8, live recordings whose tempo drifts, two hour DJ sets (whole-file decode in a browser), mono and 96 kHz files, long silence at either end. Good: one synthetic fixture of each kind goes through analysis, planning and the stem seam tail (which reads two seconds past the overlap) on Desktop and in the device studio without an error, and each gets a clean cut at worst.

2026-12-06: Desktop half in tests/test_edge_case_songs.py: each kind analysed, planned and rendered both ways, a cut at worst; a stem seam whose tail runs past B's file hears silence; songs too short for a stem seam are refused before any split. Found: 6/8 is laid out four to the bar (two of its bars per grid bar, every grid bar on a real downbeat), the grid knows three and four only. The device studio's half is T-20261206-0a43.
