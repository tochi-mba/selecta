---
id: T-20261206-6b90
title: Guards so the smells the 6 Dec scan found do not come back
area: ci
status: done
priority: normal
who: claude
created: 2026-12-06
source: smell audit, lead, 2026-12-06
commit: 6ed5f54b
---

Good: tests that fail when a module defines its own flag helper or _one_of, when a web file adds an empty catch with no comment, and when an export is used nowhere; tools/smell_scan.py kept runnable so the scan can be repeated. The full list is in docs/engineering/code-smell-audit-2026-12.md.

2026-12-06: 2026-12-06, lane smells-web: the web half is done in 4ed96226. web/src/smellGuards.test.ts fails on an empty catch in app source with no comment on its line or the line above, and on an export no other file names and its own file never uses (tests and browser specs count as users); it runs in about a second and passed. The Python half (flag helper, _one_of) and keeping tools/smell_scan.py runnable stay with the Python lane.

2026-12-06: Python half in 6ed5f54b and 8da047fa (web half in 4ed96226): tests/test_smell_guards.py fails on an own flag-on helper, an own CHECK builder or _one_of, and a function with the same body in two modules (SAME_BODY_KEPT for pairs that must differ, empty today); the file took 11 s here beside other test runs, most of it one parse of src.
