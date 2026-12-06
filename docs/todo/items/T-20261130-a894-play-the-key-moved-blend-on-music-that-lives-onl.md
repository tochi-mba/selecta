---
id: T-20261130-a894
title: Play the key-moved blend on music that lives only on a device
area: devices
status: done
priority: normal
who: claude
created: 2026-11-30
source: feat/key-moved-blend (cloud.key_moved_blend)
commit: c0028f0a
---

The key-moved blend (planner_core/recipes/key_move.py) moves the incoming song's pitch with Rubber Band, which only the Python renderer has: the cloud studio (POST /api/hosted/seams) and uploaded-music mixes play it, but on music that lives only on a device the browser's renderer refuses the script (web/src/dsp/render/engine.ts, seamMaker.ts cannotRender) and the live engine passes the option over (accountSeams.ts playAsPlanned), so a confirmed pair that only lines up once moved gets its next option there. The browser has WSOLA time-stretch (dsp/stretch.ts) bounded to 8 percent, far short of a clean five-semitone move on a full mix with vocals. Good looks like: a pitch move in the browser at Rubber Band quality (for example Rubber Band built to WebAssembly, which needs a licence check in src/selecta/modes/licence_register.json, or a formant-keeping phase vocoder measured against pedalboard on the golden songs), used by the device studio for the key-moved blend behind cloud.key_moved_blend, with renderedSeam joins unchanged; until then device music keeps passing it over.

2026-12-06: Found settled in the 6 Dec to-do check: the device studio moves pitch with the vendored Signalsmith shifter (web/src/dsp/render/pitchShift.ts); engine.ts partAudio refuses a key move only without a shifter; golden case tools/golden_cases/spins.py.
