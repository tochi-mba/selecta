---
id: T-20261129-0581
title: The launch checklist does not list Lucy's two plan settings
area: lucy
status: done
priority: high
who: claude
created: 2026-11-29
source: tests/test_launch_operator_checklist.py::test_every_setting_the_code_reads_is_in_the_checklist, failing on main since the plan path was wired; found while making lucy.cloud_plans the default, 2026-11-29
commit: 395f50c3
---

src/selecta/lucy/cloud_weft.py reads SELECTA_LUCY_PLAN_DIALECT (loose or anthropic; loose when unset) and SELECTA_LUCY_PLAN_OPS (trimmed or minimal; trimmed when unset). Neither is in docs/saas/launch-operator-checklist.md Section 11, so the test that every setting the code reads is in the checklist fails. It failed on main before the default changed; it matters more now that every account is on the plan path, because these two choose the tool text every message is sent.

Left alone here because another lane is fixing the inventory and register tests: check that lane first, and do nothing if it has added the rows.

Good looks like: two rows in Section 11 saying what each setting is, its values, that unset is the evaluated default (loose, trimmed) and that production leaves both unset, since a different value pins a different tool version that was not the one evaluated. The test passes.

2026-12-06: Found settled in triage 2026-12-06: docs/saas/launch-operator-checklist.md Section 11 now lists SELECTA_LUCY_PLAN_DIALECT and SELECTA_LUCY_PLAN_OPS (395f50c3).
