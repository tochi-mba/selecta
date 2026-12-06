---
id: T-20261204-ea43
title: A reused cloud seam's techniques are not checked against the ledger
area: library
status: done
priority: normal
who: claude
created: 2026-12-04
source: PR #231 (DJ craft) agent findings
commit: d981fc3b
---

C4 reuse checks leave_after but not technique spacing. Good: reuse respects the ledger.

2026-12-06: 2026-12-06: hosted_pairs._reusable_seam now skips a stored seam whose recorded techniques (its artifact's settings.techniques, else its move) the mix's ledger refuses, reading the mix so far as the worker does (planner_core.techniques.from_context: played, else recent_moves, and at). Code in ff3e8226 (the lead's WIP commit), test in d981fc3b: tests/test_hosted_pairs.py::test_a_reused_seam_keeps_to_the_mixs_technique_ledger passes and fails with the ledger check removed. Also fixed the file's golden mix-state test (held at the seam baseline flags).
