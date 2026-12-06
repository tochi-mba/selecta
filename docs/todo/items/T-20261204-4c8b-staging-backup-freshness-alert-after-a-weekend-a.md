---
id: T-20261204-4c8b
title: Staging backup-freshness alert after a weekend asleep
area: infra
status: done
priority: normal
who: claude
created: 2026-12-04
source: cloud power schedule, 2026-12-04
commit: e1a14083
---

Staging's backup cron jobs now run on weekdays only (12:15 and 13:15 UTC, infra/backup/render-cron.yaml), so by Monday the newest staging dump is about 71 hours old. Check the backup-freshness alert in infra/observability: if its staging threshold is shorter than that, it fires every Monday. Raise staging's threshold or exempt weekends. Production is unchanged.

2026-12-06: 2026-12-06: the staging threshold was 26 h, so it would page every Monday. The maintenance leader's backup_freshness task now sets selecta_backup_max_age_seconds from SELECTA_ENV (leader_metrics.BACKUP_MAX_AGE_S: production 26 h, staging 75 h, the Friday to Monday gap plus 3 h) and SelectaBackupFailed compares against it (26 h when absent); prometheus-rules.yaml regenerated; the runbook says so. tests/test_cloud_metrics.py (backup age cases) and tests/test_cloud_slos.py passed. The alert rules reach Grafana Cloud when infra/observability/generated/prometheus-rules.yaml is next loaded into its ruler, the same step as every rule change.
