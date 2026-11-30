---
id: T-20261130-280d
title: Staging pays for a standby maintenance instance
area: infra
status: open
priority: normal
who: owner
created: 2026-11-30
source: perf sweep 2026-11-30 (branch perf/sweep)
commit:
---

infra/render/render.yaml runs selecta-maintain-staging with numInstances: 2 on the starter plan; only one is leader, the other stands by doing nothing. At Render's list price for a starter instance (7 USD a month, from memory, not checked against the invoice) the standby costs about 7 USD a month, 84 USD a year. Production keeps two for failover, which is the point there. Decision for the owner: drop staging to one instance (a deploy or crash then leaves staging without maintenance for the restart, about a minute) or keep two so staging exercises the leader election production relies on. The blueprint was not changed.
