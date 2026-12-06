---
id: T-20261204-2b28
title: The echo tail length the limiter span uses is an estimate
area: library
status: done
priority: normal
who: claude
created: 2026-12-04
source: PR #231 (DJ craft) agent findings
commit: bacb52d2
---

limit_span counts repeats above 1% times the delay. Good: measure the tail.

2026-12-06: Measured on the rendered tails in both engines: an echo's span ends 47 to 49 ms past the last sample within 100 dB of its peak (the count is the tail itself, the pad covers filter ringing); a wash's ends about 0.1 s past it. No sound change.
