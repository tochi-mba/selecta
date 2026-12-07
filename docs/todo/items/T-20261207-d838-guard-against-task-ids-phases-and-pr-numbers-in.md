---
id: T-20261207-d838
title: Guard against task ids, phases and PR numbers in code comments
area: infra
status: open
priority: normal
who: claude
created: 2026-12-07
source: smell audit second pass, lane C1, 2026-12-07
commit:
---

T-20261207-da4e reworded the comments that named T-ids, checklist rows, phases and PR numbers (smell_scan py_task_ids_in_comments and task_ids_in_comments). Nothing stops new ones; the guard tests belong to another lane this pass. Good: tests/test_smell_guards.py and web/src/smellGuards.test.ts fail on a T-20YYMMDD-xxxx id, 'PR #N' or 'Phase N' in a code comment or docstring (not in strings, test titles or docs/), with the current count as the ceiling for checklist row ids (BZ-, BF-, SF-) that test files cite as evidence.
