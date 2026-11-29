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
