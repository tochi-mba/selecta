---
id: T-20261129-8279
title: Two maintenance tasks fail on staging: storage deletions and backup freshness get 404 from R2
area: infra
status: open
priority: normal
who: owner
created: 2026-11-29
source: staging maintenance log, 2026-11-29
commit:
---

Once selecta-maintain-staging started cleanly (2026-11-29), its log showed two tasks failing on every run. storage_deletions: a PUT to R2 answers 404 Not Found, which is what a missing bucket gives (the deletion ledger bucket, SELECTA_R2_BUCKET_DELETION_LEDGER). backup_freshness: HEAD on selecta-staging-db-dumps/LATEST answers 404, so either the bucket or the backup job's first dump does not exist. Owner steps: in Cloudflare R2, check that the bucket named in SELECTA_R2_BUCKET_DELETION_LEDGER on selecta-maintain-staging exists (the OpenTofu in infra/cloudflare creates selecta-staging-deletion-ledger) and that the backup bucket in the second account exists and the backup job has run once. Until then deleted uploads are not recorded in the ledger on staging and the backup alert has nothing to read. Check production for the same before launch. Good looks like: neither task logs a failure.

2026-12-04: the deletion ledger half is fixed. The bucket had never been created: the main Cloudflare account held only the originals, derived, exports and staging buckets. Claude created `selecta-staging-deletion-ledger` (EU jurisdiction, Standard, private, no CORS) in the dashboard; both R2 user tokens cover all buckets, so no key changed. The backup half is still open and still the owner's. No backup has ever run: the December bill has no cron jobs, so `selecta-staging-db-dumps/LATEST` was never written and the staging database has no backups. `backup_freshness` now reads a missing `LATEST` as never backed up (gauge 0, one warning line) instead of a traceback. Owner steps: in the backup Cloudflare account (a separate login) confirm `selecta-staging-db-dumps` and `selecta-staging-originals-backup` exist and make write-only keys for them; create the two staging cron jobs from `infra/backup/render-cron.yaml` in Render with those keys; and check `SELECTA_BACKUP_S3_ENDPOINT` on selecta-maintain-staging, which points at the account's global endpoint (no `.eu.`) although OpenTofu makes the dump bucket in EU jurisdiction. If staging is put to sleep at night, the 02:15 UTC dump needs the database awake.

2026-12-06: Triage 2026-12-06: still open, owner half only (backup buckets, write-only keys, the two cron jobs in Render). The deletion ledger half was fixed 2026-12-04.
