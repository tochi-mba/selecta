---
id: T-20261204-c7a2
title: Production R2 buckets do not exist while production services run and bill
area: infra
status: open
priority: high
who: owner
created: 2026-12-04
source: Cloudflare R2 dashboard and Render unbilled charges, 2026-12-04
commit:
---

On 2026-12-04 the main Cloudflare account held only staging R2 buckets (originals, derived, exports, staging, and now deletion-ledger). No selecta-production-* bucket exists. Production still runs on Render: two API instances, two gateway instances, two maintenance instances and a Pro-4gb database with a high-availability standby, about 275 USD of the roughly 340 USD a month the workspace costs (December unbilled charges). Production maintenance will fail storage_deletions and backup_freshness the same way staging did. Good looks like: either the five production buckets exist (OpenTofu in infra/cloudflare with env/production.tfvars, EU jurisdiction) before launch, or production is suspended until launch so it costs nothing while unused.

2026-12-06: Triage 2026-12-06: from T-20261124-c8aa: each production bucket needs EU jurisdiction and CORS for the app origin before hosted mode is offered (four buckets: originals, derived, exports, staging-area; the deletion ledger is the fifth).
