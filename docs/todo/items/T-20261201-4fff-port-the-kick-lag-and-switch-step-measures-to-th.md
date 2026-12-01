---
id: T-20261201-4fff
title: Port the kick-lag and switch-step measures to the device audit, then calibrate them
area: editor
status: open
priority: normal
who: claude
created: 2026-12-01
source: PR #221 smooth transitions, 2026-12-01
commit:
---

audit/checks.py now keeps 'kick lag ms' and 'switch step lu' on every seam record (not judged). The device studio's audit (web/src/dsp/render/audit.ts) does not measure them yet, and neither is a gate. Port both, and once about 40 newly rated seams carry them, test whether lag over 10 ms or a step over 1 LU separates Good from Bad; gate only if it does (the 178 older rated seams show only a mild split at 20 ms on the full-band beat check: 64% Good above, 75% below).
