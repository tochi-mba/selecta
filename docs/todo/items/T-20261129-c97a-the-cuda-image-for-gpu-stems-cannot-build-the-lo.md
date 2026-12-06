---
id: T-20261129-c97a
title: The CUDA image for gpu stems cannot build: the lock's hashes are for the CPU wheels
area: infra
status: dropped
priority: later
who: claude
created: 2026-11-29
source: staging Modal deploy, 2026-11-29
commit:
---

infra/modal/selecta_workers.py builds gpu_image by exporting the lock, stripping '+cpu' from the torch pins and installing from PyTorch's cu124 index. uv then refuses torchaudio (and would refuse torch) with a hash mismatch, because the lock's hashes belong to the CPU wheels. On 2026-11-29 this failed the whole staging deploy, CPU workers included. The gpu functions are now deployed only when the Demucs weights are allowed in Cloud (gpu_function, STEMS_ALLOWED), so the image is not built today. Before stems are allowed: give the gpu image its own resolved, hashed requirements (a second lock or a uv export for a cuda extra), and build it in CI so a broken image is caught before a deploy. Good looks like: with stems allowed, modal deploy builds both images.

2026-12-06: duplicate of T-20261201-de83
