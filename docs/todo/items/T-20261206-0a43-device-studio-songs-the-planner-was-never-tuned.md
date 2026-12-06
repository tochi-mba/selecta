---
id: T-20261206-0a43
title: Device studio: songs the planner was never tuned on, through browser analysis, planning and render
area: devices
status: open
priority: normal
who: claude
created: 2026-12-06
source: to-do clear, lane planner, 2026-12-06 (the device half of T-20261125-f6ce)
commit:
---

T-20261125-f6ce's Desktop half is held by tests/test_edge_case_songs.py: no beat, three and six to the bar, a drifting tempo, a very short song, long silence at either end, mono and 96 kHz files go through the Desktop's analysis, planning and render, a cut at worst, and a stem seam whose two-second tail runs past the end of B's file hears silence there. The device studio has no such pass. Good: the same kinds, made with web/src/dsp/analysis/synth.ts, go through analyseSong, the device planner and the device render (and the device stem moves' hand-over to native B) in a vitest without an error, each a clean cut at worst; and a two-hour set's whole-file decode in the browser is either refused before it runs out of memory or measured to fit, with the limit written where the device decides what it can hold.
