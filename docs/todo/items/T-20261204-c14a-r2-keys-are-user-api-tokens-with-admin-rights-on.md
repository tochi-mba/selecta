---
id: T-20261204-c14a
title: R2 keys are User API tokens with admin rights on every bucket
area: security
status: open
priority: normal
who: owner
created: 2026-12-04
source: Cloudflare R2 API tokens page, 2026-12-04
commit:
---

Both R2 keys on the main Cloudflare account (selecta build token, selectadj-r2-main) are User API tokens with Admin Read and Write on all buckets. Cloudflare notes that user tokens stop working if that user leaves the account, and recommends Account API tokens for production systems. Services also need only object read and write on their own environment's buckets, not admin rights on every bucket. Good looks like: account tokens scoped to object read and write on each environment's buckets, set on the Render services, and the old user tokens revoked once nothing uses them.
