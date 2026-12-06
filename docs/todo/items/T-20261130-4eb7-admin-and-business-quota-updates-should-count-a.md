---
id: T-20261130-4eb7
title: Admin and business quota updates should count a v3 storage add-on
area: billing
status: done
priority: normal
who: claude
created: 2026-11-30
source: PR #210 Phase 6
commit: 1fe605ae
---

Webhooks and maintenance set storage limits through offers.apply_storage_limit, which counts a v3 storage add-on. admin/commands.py, business/entitlement_gates.py and devstack/billing.py still call quota.set_limit with plan.storage_bytes, so a staff override drops a v3 add-on to the 5 GB trial locker until the next reconcile. Switch them to offers.apply_storage_limit.

2026-12-06: admin/commands.py (grant and revoke) and devstack/billing.py set storage through offers.apply_storage_limit; test_a_storage_limit_applies_at_once_and_survives_a_plan_override passed. business/entitlement_gates.py is left on purpose: a business workspace's limit is counted from its venues (storage_limit_bytes), not a personal plan or its add-on
