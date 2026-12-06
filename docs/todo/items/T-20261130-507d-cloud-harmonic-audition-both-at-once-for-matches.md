---
id: T-20261130-507d
title: Cloud harmonic audition: both at once for matches in different keys
area: library
status: done
priority: later
who: claude
created: 2026-11-30
source: feat/harmonic, Cloud harmonic matches
commit: 2b086d39
---

The Desktop audition moves the second song to the first one's key and speed (pedalboard time_stretch with pitch shift) and plays both at once. The browser plays the second song as recorded with the chords moved to its own key, and offers Both at once only when the keys already match and the stretches are within the WSOLA stretch's 8 percent. Good: a browser pitch shift good enough for an audition, so every match has all four stages.

2026-12-06: cloud.harmonic_both_keys: harmonicAudition shifts the WSOLA-fitted second song by the match's semitones with dsp/render/pitchShift.ts (Signalsmith), leaving the stage out where it can't load. Matches past WSOLA's 8 percent still have three stages: filed as T-20261206-6b24-style follow-up (see docs/todo, 'both at once past the browser stretch'). Vitest web/src/cloud/harmonicBothKeys.test.ts.
