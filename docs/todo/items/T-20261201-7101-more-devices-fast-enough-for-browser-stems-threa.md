---
id: T-20261201-7101
title: More devices fast enough for browser stems (threads, WebGPU or the 11 kHz preset)
area: devices
status: open
priority: normal
who: claude
created: 2026-12-01
source: docs/verification/bf-tier3-spleeter-2026-12-01.md section 3, 2026-12-01
commit:
---

On the owner's 2019 4-core laptop, onnxruntime-web's one-thread WASM build takes 5.9 s per 11.9 s segment for the Spleeter network alone (0.499 s per audio second), and the TypeScript STFT around it adds about 0.09, so that laptop measures itself over the 0.5 s gate and keeps stems off; faster desktops pass, phones will not. Ways to let more devices split, each measured before it ships: cross-origin isolation (COOP/COEP) for onnxruntime-web's threaded WASM; a WebGPU build served in parts like the model (its binary is over the host's 25 MiB limit); or Spleeter's 11 kHz preset (1024 bins, about two thirds of the work) for devices just over the gate, as its own implementation id. Good looks like: the owner's laptop splits a transition's two windows in time, measured by its own benchmark.
