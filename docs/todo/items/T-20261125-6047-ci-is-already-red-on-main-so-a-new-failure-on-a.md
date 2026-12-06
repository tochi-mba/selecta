---
id: T-20261125-6047
title: CI is already red on main, so a new failure on a One brain pull request can hide
area: ci
status: open
priority: high
who: claude
created: 2026-11-25
source: One brain edge-case pass, 2026-11-25 (ADR-0479)
commit:
---

Three failures come from main and were left alone on purpose. The owner asked that tests are not run locally, so CI is the only check, and a red run no longer means anything by itself. Each push also cancels the run before it. Good: before each merge, the failing test names on the pull request are compared with the failing names on main, and only the same set is accepted.

2026-12-06: 2026-12-06, lane ci: main is still red. On PR #238 today: pip-audit, actionlint and the docs-only check pass; Python shards failed on main's nine tests (7a65: five fixed in 19d6b442, four are Lane Lucy's), Edge shard 3's branch failures are fixed (53ce, closed) and main's Edge cases (7749) are being fixed one spec at a time; P0136 INP is filed as 5a3e; the Cloud browser suite (ff64) still walks retired pages. No run has finished all jobs since 04:20, because each push cancels the last.
