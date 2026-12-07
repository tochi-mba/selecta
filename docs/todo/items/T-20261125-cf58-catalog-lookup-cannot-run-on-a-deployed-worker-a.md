---
id: T-20261125-cf58
title: catalog.lookup cannot run on a deployed worker, and reaches hosts outside the workers' allowed list
area: infra
status: done
priority: high
who: claude
created: 2026-11-25
source: egress model, PR 149 CI
commit: ac998365
---

catalog.lookup (PR 140) sits in the cpu-light pool, but its handler opens the database itself (SELECTA_DATABASE_URL) and writes covers to R2 with the server's own credentials, so only the dev stack's worker can run it: Modal workers carry no database or storage credentials and selecta.workers.cloud registers no handler for it, so in staging and production its jobs wait in the cpu-light queue for ever (the work.queue_stuck alert will name the pool). It also calls musicbrainz.org and coverartarchive.org (redirecting to archive.org image hosts), while a remote worker only fetches signed storage URLs on *.r2.cloudflarestorage.com and SELECTA_WORKER_STORAGE_HOSTS. Good: decide where lookups run (an internal-pool task on the server, or a worker given those hosts through the gateway with signed output slots), make the allowed hosts explicit, and measure its egress.

2026-12-06: Triage 2026-12-06: a code and design choice about where lookups run; no owner step; nothing here needs the owner.

2026-12-06: 2026-12-06: lookups run on the server: work.catalogue.SERVER_JOBS names catalog.lookup; selecta maintain's catalog_lookups task (catalog.server_lookups, every 15 s, a bounded run on its own thread, needs the R2 settings) claims them from the cpu-light queue as an unregistered claimer limited to that type; workers.cloud registers no handler for it; the autoscaler's outstanding work and p95 wait leave it out. Hosts it reaches are listed in server_lookups.ALLOWED_HOSTS and the egress model's note. tests/test_catalog_server_lookups.py (5) and tests/test_cloud_worker_egress.py passed. tests/test_catalog_service.py's lookup tests need Pillow, which the local venv lacks (CI has it). Egress bytes per cover stay unmeasured until staging runs one.
