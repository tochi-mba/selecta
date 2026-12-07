---
id: T-20261124-9a69
title: Admin: per-account feature switches on the customer page
area: admin
status: done
priority: normal
who: claude
created: 2026-11-24
source: doc 07b and the coordinator's admin briefs
commit: 5ddb5518
---

The API exists (GET/PUT /api/admin/customers/{id}/flags); the console has no UI for it yet. Good: a searchable, grouped list on Configuration with on, off or default and why.

2026-12-06: AccountFlags on the customer Configuration tab behind admin.account_switches (landed in the lead's wip(admin) 5ddb5518, finished in c1b80cbf); AccountFlags.test.tsx (4) and test_one_accounts_feature_switch_round_trips_with_its_version passed
