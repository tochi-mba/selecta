---
id: T-20261201-de83
title: Stems on a T4: fix the CUDA worker image or drop the T4 function
area: infra
status: done
priority: later
who: claude
created: 2026-12-01
source: infra/modal/selecta_workers.py CUDA_STEMS, 2026-12-01
commit: 4711de48
---

The gpu pool's T4 function (gpu_stems) uses a CUDA image whose build fails: its requirements come from uv export with the lock's hashes, which are for PyTorch's CPU wheels, so installing the cu124 wheels refuses them (2026-11-29, it took the whole Modal deploy down). Stems now run Spleeter (workers.stems_window), which runs well on CPU, so CUDA_STEMS is False and only the CPU fallback (gpu_stems_fallback) deploys; the autoscaler's first T4 start fails and it reads that as no capacity. Good looks like either: the CUDA image builds (uv export --no-hashes for the GPU image, or a separate locked CUDA group), CUDA_STEMS is turned on and a T4 worker separates a window; or the T4 function and its image are removed and the gpu pool's primary is the CPU function, so no start ever fails.

2026-12-06: 2026-12-06: dropped the T4: Spleeter runs on CPU, so the CUDA image, cuda_function and CUDA_STEMS are gone, gpu_stems is the 8 vCPU CPU function and MODAL_FUNCTIONS gpu has no fallback, so no start fails and reads as no capacity. ADR-0396 SC-0396-03 and the cloud checklist note it. tests/test_cloud_infra.py, tests/test_cloud_modal_workers.py, tests/test_cloud_autoscale.py passed. Takes effect with the next Modal deploy (the staging deploy runs it).
