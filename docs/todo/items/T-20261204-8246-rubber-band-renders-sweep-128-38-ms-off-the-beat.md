---
id: T-20261204-8246
title: Rubber Band renders sweep-128 38 ms off the beat (the browser renders it 13 ms off)
area: library
status: done
priority: high
who: claude
created: 2026-12-04
source: PR #231 golden regeneration (sweep-128)
commit: f51c1626
---

The golden case sweep-128 (filter sweep, B at 128 BPM stretched to 124) fails its own beat alignment check in the Desktop and cloud engine: 37.7 ms against a 20 ms limit, the same value in main's old fixture and the regenerated one, so it predates PR #231. The browser's WSOLA render of the same script measures 13.1 ms and passes, so deviceRender.golden.test.ts lists the check as known apart for this case. In cloud mode such a seam fails audit and is repaired or falls back. Find where the 38 ms comes from (Rubber Band R3 latency or transient placement at this ratio, the warp, or the audit's beat picking under the low-pass), fix it, regenerate the fixture and remove the exception. Good: Python's beat alignment for sweep-128 is under 20 ms and the exception is gone.

2026-12-06: Where the 37.7 ms came from: 23 ms of it was the audit timing beats on the sweep's filtered sides. A filter moves no beat but takes a side's attacks away, so the strongest onset near a beat was often another one: filter-sweep-8, two songs on one exact grid with nothing stretched, read 15.2 ms on its filtered sides and 0.0 on the same sides without their filters. render() now keeps each filtered side without its sweep filters (Rendered.a_beats, browser aBeats) and both audits time beats there. sweep-128 then reads 14.5 ms with Rubber Band (pass), 2.9 with Signalsmith (pass) and 21.8 with WSOLA (fail), so the Signalsmith golden drops its exception and the WSOLA golden keeps one under WSOLA's own to-do (T-20261126-afe7). Fixtures move in the one regeneration commit.

2026-12-06: Beats timed on each side before its sweep filters; regenerated in c544d44a: filter-sweep-8 15.2 to 0 ms, sweep-128 37.7 to 14.5 ms, passing.
