---
id: T-20261204-c6ab
title: Web clients from before the craft foundation play a new vinyl brake script without the brake
area: library
status: done
priority: normal
who: claude
created: 2026-12-04
source: PR #231 (DJ craft) agent findings
commit:
---

Old clients read only meta.vinyl_brake; the brake moved to meta.fx. Good: nothing to do once old bundles age out; check none are pinned.

2026-12-06: Found settled in the 6 Dec to-do check: nothing pins an old bundle. web/public/cloud-sw.js loads pages network first, and web/public/kiosk-sw.js, which pins, serves the kiosk, which imports no dsp or engine code.
