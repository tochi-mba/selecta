---
id: T-20261204-8246
title: Rubber Band renders sweep-128 38 ms off the beat (the browser renders it 13 ms off)
area: library
status: open
priority: high
who: claude
created: 2026-12-04
source: PR #231 golden regeneration (sweep-128)
commit:
---

The golden case sweep-128 (filter sweep, B at 128 BPM stretched to 124) fails its own beat alignment check in the Desktop and cloud engine: 37.7 ms against a 20 ms limit, the same value in main's old fixture and the regenerated one, so it predates PR #231. The browser's WSOLA render of the same script measures 13.1 ms and passes, so deviceRender.golden.test.ts lists the check as known apart for this case. In cloud mode such a seam fails audit and is repaired or falls back. Find where the 38 ms comes from (Rubber Band R3 latency or transient placement at this ratio, the warp, or the audit's beat picking under the low-pass), fix it, regenerate the fixture and remove the exception. Good: Python's beat alignment for sweep-128 is under 20 ms and the exception is gone.
