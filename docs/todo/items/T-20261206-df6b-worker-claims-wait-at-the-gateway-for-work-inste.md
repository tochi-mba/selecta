---
id: T-20261206-df6b
title: Worker claims wait at the gateway for work instead of asking every 2 seconds
area: infra
status: open
priority: normal
who: claude
created: 2026-12-06
source: Lane Infra, T-20261129-6848, 2026-12-06
commit:
---

An idle Cloud worker asks the gateway's /internal/workers/claim for work every 2 seconds (workers/cloud.py IDLE_POLL_S, set in 4711de48; it was 0.5 s). ADR-0396 describes a long-poll claim: the gateway holds a claim open until a job of the worker's pool is queued or about 25 seconds pass. Good: the gateway answers a claim as soon as work arrives (a queued job wakes waiting claims in the gateway process, with the poll kept as the fallback across processes), an idle worker makes about 2 requests a minute instead of 30, a job waits no longer to start than it does now, and tests cover the wake-up, the timeout and a worker dismissed while it waits.
