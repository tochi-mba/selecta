---
id: T-20261204-ac5f
title: Check staging's bill a week after it started sleeping
area: infra
status: open
priority: normal
who: claude
created: 2026-12-04
source: cloud power schedule (docs/operations/cloud-power.md), 2026-12-04
commit:
---

Staging sleeps outside weekdays 09:00 to 18:00 UK time from the merge of the cloud power workflow. A week later, open Render's billing page and record the real staging saving against the roughly $45 a month estimate, and whether a suspended Postgres (selecta-db-staging) still bills storage. Write the answer here and in the runbook.
