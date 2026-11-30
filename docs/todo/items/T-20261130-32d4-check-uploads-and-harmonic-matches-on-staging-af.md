---
id: T-20261130-32d4
title: Check uploads and Harmonic matches on staging after the worker move
area: storage
status: open
priority: high
who: either
created: 2026-11-30
source: feat/offload-api, upload checks on workers
commit:
---

After the staging deploy of storage.upload_check_worker and cloud.harmonic_background: upload a few hundred songs from Upload music and watch that each says Checking after its bytes are sent, then Added or the refusal; that /api/status stays fast on the Service health page while they upload; that the Workers page shows cpu-light workers starting for upload.check; that a device upload queue still finishes; and that Harmonic matches fills in with the page closed. Nothing of this was run in a browser on this branch.
