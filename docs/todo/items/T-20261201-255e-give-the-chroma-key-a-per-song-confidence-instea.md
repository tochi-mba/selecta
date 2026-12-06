---
id: T-20261201-255e
title: Give the chroma key a per-song confidence instead of a constant
area: editor
status: done
priority: normal
who: claude
created: 2026-12-01
source: Key detector decision, 2026-12-01
commit: b6ec6cb3
---

Cloud keeps the chroma key (S-KEY and the other key models are not commercially usable; T-20261125-9e2e). Its confidence is a constant 0.2 (analysis/pipeline.py, web/src/dsp/analysis/songKey.ts), so the planner trusts a clear key and a muddy one the same. Give it a per-song confidence from how far the best key's profile correlation stands above the runner-up's (and above the relative and fifth neighbours), the same rule in Python and the browser port, with a test on synthetic chroma; then let _key_penalty scale by it as the research's p_key suggests.

2026-12-06: Found settled in the 6 Dec to-do check: per-song confidence from the key margin in src/selecta/analysis/key.py:154-156 and web/src/dsp/analysis/songKey.ts, tested in songKey.test.ts; choose.py scales trust by it.
