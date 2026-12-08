---
id: T-20261207-d7fb
title: Lucy and app.state over-defence: one flag-rules accessor and typed context
area: lucy
status: done
priority: normal
who: claude
created: 2026-12-07
source: smell audit second pass, lead, 2026-12-07 (docs/engineering/code-smell-audit-2026-12.md)
commit: 9ea25560b
---

`getattr(app.state, "flag_rules", None)` is probed 19 times though only api_cloud.py:332 and gateway_cloud.py:100 set it; lucy/cloud_actions_run.py:86-89 probes six context fields with getattr; lucy/cloud_ops.py:79 and 96, lucy/cloud_jobs.py:157 check types the callers already fix. Good: one accessor, the attribute set on every app, a typed context, guards only at the trust boundary.

2026-12-07: flags.rules.app_rules is the one reader of app.state.flag_rules (11 getattr probes and an unset rule_cache fallback gone); cloud_actions_run.env_of reads action fields only from an ActionCtx; cloud_ops track fields and cloud_jobs playing song read the context directly. Passed: test_lucy_cloud_actions, test_lucy_cloud_actions_units, test_lucy_cloud_ops, test_local_media_places, test_admin_console_safety, test_cloud_api_import_weight, test_flags, test_smell_guards.
