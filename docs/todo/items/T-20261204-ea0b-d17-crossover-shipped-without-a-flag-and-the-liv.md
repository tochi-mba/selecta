---
id: T-20261204-ea0b
title: D17 crossover shipped without a flag, and the live stretched entry is still WSOLA
area: devices
status: open
priority: normal
who: owner
created: 2026-12-04
source: PR #231 (DJ craft) agent findings
commit:
---

Live EQ now uses an LR4 crossover (max 0.0104 dB from renders); live stretched entries still use WSOLA. Good: listen, then decide whether live stretch moves to Signalsmith.

2026-12-06 (lane engines): The decision is the owner's ears; the measurements are in. Signalsmith Stretch already stretches made-ahead clips behind `render.device_stretch` (render/warpSignalsmith.ts): on the regenerated golden fixtures 0.963 to 0.993 of Rubber Band's onsets fall within 10 ms of its own (WSOLA 0.888 to 0.935), median 0 ms, loudness within 0.2 LU. The live stretched entry (web/src/dsp/seamProvider.ts, `timeStretch` in stretch.ts) is still WSOLA. The owner's listen: in the Cloud site on a computer, play three transitions between songs 4 BPM or more apart with the made-ahead clip not ready in time (so the live fallback plays; for example skip straight to the last seconds of a song right after it starts), and listen to B's first bars as they come in stretched: warble, doubled drum hits or a smeared voice there mean the live entry should move to Signalsmith too; if it sounds clean, WSOLA stays. Say which, and Claude builds the move behind a flag. The missing flag on the D17 crossover is filed on its own as T-20261206-9a02.
