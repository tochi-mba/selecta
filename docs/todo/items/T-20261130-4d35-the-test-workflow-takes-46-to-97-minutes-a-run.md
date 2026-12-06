---
id: T-20261130-4d35
title: The test workflow takes 46 to 97 minutes a run
area: ci
status: open
priority: normal
who: claude
created: 2026-11-30
source: perf sweep 2026-11-30 (branch perf/sweep)
commit:
---

The test workflow takes 46 to 97 minutes of wall time a run (last fully green run 44922186912: 46 min; recent pull request runs 56 to 97 min, most cancelled by a newer push). Longest jobs in the green run: Python tests on Windows 44 and 31 min a shard (now 3 shards with a 60 min limit), Edge E2E 32 and 29 min, Cloud PostgreSQL 15 to 19 min a shard (up to 35 min in a recent run), Cloud E2E 16 and 11 min, flag sweep 13 and 4 min (uneven shards). The repository is public, so minutes are not billed; the cost is waiting. Nothing was changed. Candidates, each needing a measured trial: run the Windows pytest shards without coverage and take coverage from the Linux shards only; balance shards by recorded test time instead of by count; pytest-xdist on the SQLite shards; skip Edge E2E and the flag sweep when a pull request touches no file under web/ or the flags.

2026-12-06: 2026-12-06: on PR #238 (run 47630801928) Python shards 2 and 3 were cut off by the 60-minute job limit at about 95% and 94% of their tests (pytest's KeyboardInterrupt at 59 minutes), so about 5% of their tests never ran and 'verify' read Python as cancelled. The Python job now runs four shards (only verify is a required check, and it collects coverage by the pattern python-coverage-*). The rest of this item (coverage only on Linux, balance by recorded time, xdist, skipping browser jobs for changes outside web/) still stands.
