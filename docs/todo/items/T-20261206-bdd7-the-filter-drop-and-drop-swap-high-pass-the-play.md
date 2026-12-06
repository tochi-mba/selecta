---
id: T-20261206-bdd7
title: The filter drop and drop swap high-pass the playing song from the clip's first sample
area: library
status: open
priority: normal
who: claude
created: 2026-12-06
source: to-do clear, lane engines, 2026-12-06
commit:
---

recipes/exits.py drop_swap and hp_tension_cut give A a highpass sweep(start, cut, 70 Hz, ...) whose curve holds 70 Hz from the clip's first sample, long before the breath or the sweep starts. Measured on the golden kit's songs (124 BPM, synthetic kick with sub content): the clip's first 0.5 s of A plays 1.56 dB under native A (-15.68 against -14.12 dB) and its first samples differ from a plain cut's by 0.126, so the join from native A into the clip steps the sub-bass down, and A's 3 s before the drop swap's breath reads 2.1 dB under plain A (its entry level 2.92 dB fails though B matches A). Good: A's high-pass is open (bypassed, no filter) until the shaping begins and sweeps from there, in render/dsp.py and web/src/dsp/render/filters.ts at parity (golden case for each move), behind a flag that ships off; the owner listens to a filter drop and a drop swap with it on and off (the step two bars before the cut, the sub-bass at the clip's start) before it goes on.
