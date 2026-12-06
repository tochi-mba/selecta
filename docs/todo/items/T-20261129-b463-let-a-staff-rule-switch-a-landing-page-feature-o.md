---
id: T-20261129-b463
title: Let a staff rule switch a landing page feature off for visitors
area: admin
status: done
priority: later
who: claude
created: 2026-11-29
source: PR #172, landing page build (src/selecta/flags/signed_out.py)
commit: 1b1d49c9
---

The landing page's features are decided before anyone signs in, so there is no account for a targeting rule to match: they follow the build layer only (JSON defaults and SELECTA_FLAGS), said on GET /api/status, which must answer without the database. A kill switch or an Off for everyone rule made in the staff console for cloud.try_blend or the other landing flags therefore does not reach a signed-out visitor until the service is restarted with the flag off. Good looks like: the answers on /api/status also honour global rules (kill switch, schedule) from the per-process rules cache without a database read on the request, or the console says plainly on these five flags that rules do not apply to visitors.

2026-12-06: flags/signed_out.py answers(snapshot): an enabled kill switch, or the first schedule with no segment conditions, switches a landing feature off for visitors; rules naming accounts, plans or a percentage are left out and rules never switch on what the build leaves off. /api/status reads the process's snapshot through the new RulesCache.held() with no database read (the LISTEN connection loads it on connect and on every rule change; signed-in requests refresh it on SQLite). The Flags page says on these eleven flags which rules reach visitors. tests/test_flags_signed_out.py (two new, one through /api/status on SQLite), test_cloud_api status, test_cloud_admin_flags and AdminArea.test.tsx passed
