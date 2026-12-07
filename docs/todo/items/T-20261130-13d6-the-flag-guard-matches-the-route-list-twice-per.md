---
id: T-20261130-13d6
title: The flag guard matches the route list twice per request
area: infra
status: done
priority: later
who: claude
created: 2026-11-30
source: perf sweep 2026-11-30 (branch perf/sweep)
commit: f2f819b0
---

flags.guard.owner_of walks all 484 API routes to find a request's owning flag, and runs twice per request (the build guard and the account middleware), then FastAPI walks them a third time to dispatch. Measured on Windows: 0.07 ms for an early route, 0.24 ms for POST /api/playback/heartbeat (route 239), 0.43 ms for a path with no route, per walk. Good looks like: the owner is found once per request and kept in the request scope. Small; listed so it is not measured again.

2026-12-06: 2026-12-06: flags.guard keeps the matched route and its owner in the request scope; the build guard, the account middleware and the strict check share one walk. tests/test_cloud_flag_gate.py::test_the_flag_guard_walks_the_route_list_once_per_request passed.
