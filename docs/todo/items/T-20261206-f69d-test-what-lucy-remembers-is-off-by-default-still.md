---
id: T-20261206-f69d
title: test_what_lucy_remembers_is_off_by_default still expects the flag off
area: lucy
status: done
priority: normal
who: claude
created: 2026-12-06
source: to-do clear, lane planner, 2026-12-06
commit: a313d65b
---

39f46e14 turned What Lucy remembers on by default and updated tests/tenant_isolation_taste_routes.py, but tests/test_taste_routes.py::test_what_lucy_remembers_is_off_by_default still asks for a 403 flag_off and gets 200, so it fails on feat/todo-clear. Good: the test says what is true with the flag on (and checks the 403 with the flag turned off), and passes.

2026-12-06: The route test now checks 200 by default and 403 flag_off with learning.lucy_memory turned off (test_what_lucy_remembers_is_on_by_default_and_refused_when_off passes).
