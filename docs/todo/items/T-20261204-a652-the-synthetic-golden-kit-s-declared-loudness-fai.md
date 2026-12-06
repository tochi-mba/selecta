---
id: T-20261204-a652
title: The synthetic golden kit's declared loudness fails almost every blend's entry level
area: library
status: done
priority: high
who: claude
created: 2026-12-04
source: PR #231 (DJ craft) agent findings
commit: 17ddb992
---

Golden audits fail entry level by about 3 dB because the kit's declared LUFS differ from what the audio measures, so golden verdicts mean little. Good: the kit declares measured loudness and the golden audits pass where the music is right.

2026-12-06: The kit now declares each synthetic song's loudness and peak as the analysis measures them (features.loudness on its mix: a124 -14.44 LUFS / -1.98 dBFS, b124 -15.04 / -3.05, b126 -14.93 / -2.68, b128 -15.10 / -2.20, b132 -14.81 / -1.90, mashup songs -14.44 and -15.02). It used to declare -13.0 and -15.5, so B was gained 2.5 dB over A where the audio needs 0.6. Audited with the new kit (Desktop engine): every blend, cut and exit now passes entry level (0.46 to 1.20 dB against 2.5); blend-8-nudged-hot keeps its deliberately hot B and fails it (5.7 dB), as it should. The lift lane keeps its own deliberate facts. Fixtures regenerate in the one regeneration commit after T-20261126-afe7's cap.

2026-12-06: The kit declares each song's loudness and peak as the analysis measures them; the fixtures regenerated with it in c544d44a, where entry level now passes on the blends and cuts.
