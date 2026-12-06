---
id: T-20261124-c58a
title: Admin: segments and bulk configuration (e.g. hosted storage for a list or a saved filter)
area: admin
status: done
priority: normal
who: claude
created: 2026-11-24
source: doc 07b and the coordinator's admin briefs
commit: 339908d0
---

Bulk grant of plan time exists with dry run and delay; segments and other bulk configuration do not.

2026-12-06: admin/segments.py: saved lists (emails or ids, kept as workspace ids) and filters (plan, joined dates, cloud library) on Customers; one feature switched for a segment with a dry run, the count typed and a delayed action (accounts.bulk_configure, 15 minutes, cancellable), at most 500, one flag rules version; every save, archive and run audited; behind admin.segments; tests/test_admin_segments.py (2, SQLite), Segments.test.tsx and AdminArea.test.tsx passed
