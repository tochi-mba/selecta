---
id: T-20261206-3f74
title: Harmonic audition: both at once past the browser stretch's 8 percent
area: library
status: open
priority: later
who: claude
created: 2026-12-06
source: to-do clear, lane library, 2026-12-06
commit:
---

T-20261130-507d gave chord matches in two keys their fourth stage (cloud.harmonic_both_keys: WSOLA fits the second song's length, the render's Signalsmith pitch shifter moves its key). A match whose two passages differ in length by more than the WSOLA stretch's 8 percent (dsp/stretchLimits.ts) still has three stages, where the Desktop stretches any ratio. Good: fit those with the Signalsmith stretcher's own time stretch (process with different input and output counts, latency taken off as pitchShift.ts does), or by resampling and moving pitch and formants back, checked by ear, so every match has all four stages.
