---
id: T-20261130-4eb7
title: Admin and business quota updates should count a v3 storage add-on
area: billing
status: doing
priority: normal
who: claude
created: 2026-11-30
source: PR #210 Phase 6
commit:
---

Webhooks and maintenance set storage limits through offers.apply_storage_limit, which counts a v3 storage add-on. admin/commands.py, business/entitlement_gates.py and devstack/billing.py still call quota.set_limit with plan.storage_bytes, so a staff override drops a v3 add-on to the 5 GB trial locker until the next reconcile. Switch them to offers.apply_storage_limit.
