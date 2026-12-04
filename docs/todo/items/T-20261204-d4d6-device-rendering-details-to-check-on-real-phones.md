---
id: T-20261204-d4d6
title: Device rendering details to check on real phones
area: devices
status: open
priority: normal
who: claude
created: 2026-12-04
source: PR #231 (DJ craft) agent findings
commit:
---

Signalsmith CPU and the 13 biquads per layer unmeasured on phones; Safari always gets the 32 MB clip bound; the speed gate stops measuring for 30 days after refusing; failure retries are per visit; the brake's position clock runs slightly ahead; renderWaitMs assumes the 15 s stretch timeout. Good: measured on a phone and tuned.
