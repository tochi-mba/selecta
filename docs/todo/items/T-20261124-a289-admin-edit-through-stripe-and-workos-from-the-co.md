---
id: T-20261124-a289
title: Admin: edit through Stripe and WorkOS from the console
area: admin
status: done
priority: high
who: claude
created: 2026-11-24
source: docs/saas/07b-admin-console.md Integrations
commit:
---

The agent could not verify WorkOS endpoints from the docs. It needs the reference pasted or allowed.

2026-12-06: Found mostly built in the 6 Dec to-do check: Stripe cancel, retry, refund and portal from the console (src/selecta/admin/stripe_admin.py:160-264) and WorkOS sessions (workos_admin.py:38,55). What is left (staff membership, invitations and MFA state) is exactly T-20261124-911c, which carries it.
