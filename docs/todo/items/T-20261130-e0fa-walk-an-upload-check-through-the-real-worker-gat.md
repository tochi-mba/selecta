---
id: T-20261130-e0fa
title: Walk an upload check through the real worker gateway in the contract test
area: storage
status: done
priority: high
who: claude
created: 2026-11-30
source: feat/offload-api, upload checks on workers
commit:
---

Upload checks now run as upload.check jobs on cpu-light workers (storage.upload_check_worker). Tests cover the job, the gateway's signing (cloud_ports.signed_inputs), the applier, the worker handler on every hostile file and the web watchers, each on its own, but no test walks one upload through the real gateway app and the real remote worker client the way tests/test_hosted_gateway_contract.py walks the hosted jobs. Good: a contract test that plans and completes an upload, drains the cpu-light pool through create_gateway_app and RemoteWorkerClient with fake object storage at its HTTP edge, and sees the upload accepted, its analysis queued and upload.checked published.

2026-11-30: tests/test_hosted_gateway_contract.py walks an upload check through the real gateway app and remote worker client
