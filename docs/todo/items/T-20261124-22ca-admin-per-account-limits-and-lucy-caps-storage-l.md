---
id: T-20261124-22ca
title: Admin: per-account limits and Lucy caps (storage, Lucy turns, devices, rooms, model tier)
area: admin
status: done
priority: normal
who: claude
created: 2026-11-24
source: doc 07b and the coordinator's admin briefs
commit: 1fe605ae
---

Doc 07b section 2 of the owner's brief. Today only a whole-plan override (Grant time) exists.

2026-12-06: account_limits (storage, analyses, transition rendering, work ahead, exports) behind admin.account_limits, read by usage.allowances and billing.offers; Lucy keeps its per-account factor; devices, rooms and model tier filed as T-20261206-02d4; tests/test_admin_account_limits.py (4, SQLite), AccountLimits.test.tsx, test_cloud_usage_allowances.py passed
