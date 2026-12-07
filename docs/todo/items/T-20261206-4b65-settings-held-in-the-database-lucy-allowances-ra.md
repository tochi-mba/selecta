---
id: T-20261206-4b65
title: Settings held in the database: Lucy allowances, rate limits, room defaults, session length
area: admin
status: open
priority: normal
who: claude
created: 2026-12-06
source: to-do clear, lane admin, 2026-12-06
commit:
---

T-20261124-a859 built admin/platform_settings.py (history, roll back, which wins over an environment variable) with the support address and each plan's analyses, rendering, work ahead and exports. Left from its title: Lucy's monthly turns per plan (Plan.lucy, read in lucy and usage/meters), rate limits (cloud.rate_limits settings), room defaults (rooms/tiers.py, the Rooms lane's files) and the staff session length (authz/check.py STAFF_SESSION_SECONDS, a security control, so it needs the Owner's say on bounds). Good: each is a key in platform_settings.registry() with its reader wired and a test that the reader follows it.
