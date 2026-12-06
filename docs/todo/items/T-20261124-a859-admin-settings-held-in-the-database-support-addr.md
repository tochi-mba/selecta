---
id: T-20261124-a859
title: Admin: settings held in the database (support address, plan limits, Lucy allowances, rate limits, room defaults, session length) with history and roll back
area: admin
status: done
priority: normal
who: claude
created: 2026-11-24
source: doc 07b and the coordinator's admin briefs
commit: 7053faa4
---

Designed in doc 07b; not built. Each setting shows its value, default, last change, history and roll back, and which wins when an environment variable also sets it.

2026-12-06: admin/platform_settings.py: support address and each plan's allowances with history, roll back and which wins over the variable, on System behind admin.platform_settings; tests/test_admin_platform_settings.py (3, SQLite), supportEmail.test.ts, authConfig and AccountData tests passed; Lucy allowances, rate limits, room defaults and session length filed as T-20261206-4b65
