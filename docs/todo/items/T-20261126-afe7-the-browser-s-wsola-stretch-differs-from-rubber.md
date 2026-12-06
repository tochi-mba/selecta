---
id: T-20261126-afe7
title: The browser's WSOLA stretch differs from Rubber Band enough to move audit numbers, and refuses more than 60 s of source
area: devices
status: open
priority: high
who: owner
created: 2026-11-26
source: docs/engineering/device-render.md (device render golden fixtures, family b)
commit:
---

web/src/dsp/render renders stretched transitions through web/src/dsp/stretch.ts (WSOLA) where the Desktop uses Rubber Band. On the three stretched fixtures every audit verdict matched, loudness was within 0.19 LU, but only 77 to 94 percent of the Desktop's onsets had a browser onset within 10 ms (median 0 to 2.9 ms, worst 44 ms), beat alignment read up to 5 ms apart, the true peak 0.39 dB apart on one, and the drift the renderer corrects was 9 to 11 ms against Rubber Band's 3 to 22. WSOLA also refuses more than 60 s of input, so a 32-bar blend cannot be rendered on the device. Good: a stretcher measured against Rubber Band on web/src/dsp/golden/device-render (Rubber Band WASM or Signalsmith, which needs the owner's permission to download), injected as a render/warpStretch.ts Stretcher with its own id, with no length cap below a long blend.

2026-12-06 (lane engines): Built and measured. Signalsmith Stretch 1.3.2 stretches warps behind `render.device_stretch` (off; render/warpSignalsmith.ts, with its own id `web-render-1+signalsmith-stretch-1.3.2-warp-v1`), with no length cap: a script stretching more than a minute of song is refused only under WSOLA, and the device studio sends a long blend to Signalsmith when the flag is on (a0086b34). Against Rubber Band on the regenerated fixtures (c544d44a): 0.981, 0.974, 0.963 of its onsets within 10 ms on blend-126, sweep-128 and ramp-132 (WSOLA 0.935, 0.905, 0.888), median 0 ms on all, 0.993 on the key move, and 0.986 on the new long-blend-126 (68.6 s of B stretched), which WSOLA refuses; loudness within 0.2 LU everywhere. The owner's listen: in the Cloud site on a computer with `cloud.device_render` on, turn `render.device_stretch` on, and let the device make three blends between songs at different tempos (a gap of 4 BPM or more), at least one a long 32-bar blend; play each through the overlap and listen for held notes and voices staying smooth (no warble or doubled transients) and the long blend arriving at all rather than being stepped over. Compare against the same pairs with the flag off. If they sound as good or better, leave it on.
