---
id: T-20261130-3b7b
title: Export and seam workers load torch they never use
area: infra
status: done
priority: normal
who: claude
created: 2026-11-30
source: perf sweep 2026-11-30 (branch perf/sweep)
commit: 1b85b1c2
---

workers.engine_handlers imports analysis.pipeline at load, so export and seam-render workers load torch and librosa (292 MB and 12.2 s to import selecta.workers.cloud on Windows, against 60 MB and 1.1 s for cpu-light after the sweep) though only analyse.song runs the beat tracker and key model. A worker is billed from its first second (export and cpu-heavy: 4 CPU, 8 GB, 0.24 USD an hour in infra/workers/pools.json). Good looks like: the pipeline is imported inside the analyse handler, and tests/test_cloud_worker_import_weight.py holds the export pool to no torch. Not measured on the Linux image or on Modal.

2026-12-06: 2026-12-06: engine_handlers imports the analysis pipeline and waveform_peaks inside analyse.song only; export, seam and cpu-light workers import no torch, librosa or scipy. tests/test_cloud_worker_import_weight.py now checks cpu-light, export and cpu-heavy (test in 4711de48), 5 passed; tests/test_cloud_engine_handlers.py 17 passed.
