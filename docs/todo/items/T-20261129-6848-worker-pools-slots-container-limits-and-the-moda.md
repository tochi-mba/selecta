---
id: T-20261129-6848
title: Worker pools: slots, container limits and the Modal client version disagree between files
area: infra
status: done
priority: normal
who: claude
created: 2026-11-29
source: autoscaler fix, 2026-11-29
commit: 4711de48
---

Found while fixing the autoscaler (2026-11-29). None of these stops a first worker; each makes scaling less exact.

1. infra/workers/pools.json says a cpu-light worker has 2 slots (slots_per_worker), but workers/cloud.py registers every worker with slots=1, so the leader sizes cpu-light for half the workers it needs. Make the two agree (one job at a time is what a 1 vCPU container can do, so 1 in pools.json is likely right).
2. pools.json allows more workers than the Modal functions allow containers (cpu-heavy 32 against max_containers 2 on staging and 10 on production; cpu-light 16 against 4 and 20). The launcher copes (it starts nothing while Modal has a start waiting), but the max_workers alert never fires at the real limit. Put the per-environment limits in one place.
3. infra/deploy/release.sh deploys with modal==0.73.133 while the service image calls Modal with client 1.6.4 (uv.lock). Pin one version for both and check a deploy with it.
4. An idle Cloud worker asks the gateway for work every 0.5 seconds (WorkerRunner idle_s). The ADR describes a long-poll claim; until that exists, a longer idle wait for remote workers would cut gateway load.
5. The spend meter charges what the leader decided, not what ran: a worker's five idle minutes before it ends are not counted. Modal's own budget stays the hard stop; consider charging from live workers.

Good looks like: the pools file, the Modal app and the worker agree on slots and limits, and one pinned Modal client is used everywhere.

2026-12-06: 2026-12-06: pools.json is the one place for sizes: max_workers per environment ({staging, production}), read by the autoscaler (SELECTA_MODAL_ENVIRONMENT) and by infra/modal/selecta_workers.py as max_containers, cpu, memory and timeout; cpu-light slots_per_worker 1 to match workers/cloud.py; release.sh deploys with modal==1.6.4 like the workflows and uv.lock; idle Cloud workers poll every 2 s (IDLE_POLL_S); the spend meter charges max(wanted, running) workers. The ADR's long-poll claim stays a design for later. tests/test_cloud_infra.py (sized_from_the_pools_file, modal_client_the_lock_pins), tests/test_cloud_autoscale_leader.py::test_workers_still_running_are_charged_though_none_are_wanted passed. Next staging deploy (deploy.yml staging_hooks) is the check of the 1.6.4 client.
