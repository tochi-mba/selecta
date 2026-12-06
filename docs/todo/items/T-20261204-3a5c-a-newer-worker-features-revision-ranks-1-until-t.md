---
id: T-20261204-3a5c
title: A newer worker features revision ranks -1 until the API catches up
area: infra
status: done
priority: normal
who: claude
created: 2026-12-04
source: PR #231 (DJ craft) agent findings
commit: 957a54e5
---

In a rolling deploy facts from a newer worker rank below old ones briefly. Good: rank by known revisions without penalising newer.

2026-12-06: 2026-12-06: facts.rank places a python-beatthis-<version>[.<revision>] newer than this code's (ANALYSIS_VERSION, FEATURES_REVISION) above every known implementation, ordered by version then revision, so wins() keeps a newer worker's facts and hosted_facts.outdated no longer queues them for refresh; other unknown names still rank -1. tests/test_device_beat_sources.py::test_a_newer_python_analysis_ranks_above_this_codes_during_a_rolling_deploy and tests/test_hosted_refresh.py passed.
