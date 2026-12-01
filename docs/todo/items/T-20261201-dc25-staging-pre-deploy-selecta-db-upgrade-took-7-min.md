---
id: T-20261201-dc25
title: Staging pre-deploy 'selecta db upgrade' took 7 min 43 s with nothing to migrate
area: infra
status: open
priority: normal
who: claude
created: 2026-12-01
source: staging deploy of f02252b3, 2026-12-01 18:12 to 18:20
commit:
---

The #221 merge's staging deploy ran its pre-deploy step from 18:12:34 to 18:20:17 and printed 'lc0498act01 -> lc0498act01' (no migration). The 16:55 deploy's same step took 48 s. The whole deploy waits on it, and while it runs the old instance serves alone. Cause not found: env.py and migrate.upgrade take no advisory lock; candidates are a lock on alembic_version held by another session, a slow database connection, or the pre-deploy instance's 0.5 CPU loading 94 migrations and every table. Good: the step finishes in under a minute when nothing changes, and a slow one says what it waits on (log before connecting, after connecting, and before upgrade).
