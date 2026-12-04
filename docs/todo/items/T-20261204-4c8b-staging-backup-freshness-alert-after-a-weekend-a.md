---
id: T-20261204-4c8b
title: Staging backup-freshness alert after a weekend asleep
area: infra
status: open
priority: normal
who: claude
created: 2026-12-04
source: cloud power schedule, 2026-12-04
commit:
---

Staging's backup cron jobs now run on weekdays only (12:15 and 13:15 UTC, infra/backup/render-cron.yaml), so by Monday the newest staging dump is about 71 hours old. Check the backup-freshness alert in infra/observability: if its staging threshold is shorter than that, it fires every Monday. Raise staging's threshold or exempt weekends. Production is unchanged.
