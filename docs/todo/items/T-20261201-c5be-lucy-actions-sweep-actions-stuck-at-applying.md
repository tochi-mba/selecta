---
id: T-20261201-c5be
title: Lucy actions: sweep actions stuck at applying
area: lucy
status: done
priority: later
who: claude
created: 2026-12-01
source: feat/lucy-actions-server (docs/engineering/lucy-actions.md, Part B)
commit: 446a0e55
---

Accept claims the row (status applying) before it runs the step. A process that dies between the claim and the end leaves it applying for ever, and the card shows Applying. Good: a sweep that marks an applying row older than a minute (and not a page-run kind) failed with plain words, so Try again works.

2026-12-06: lane lucy: cloud_actions_store.sweep_stuck fails an applying action older than a minute (not a page-run kind, not handed to a page) with plain words, when its conversation's cards are read or it is pressed, so Accept works again. New test in tests/test_lucy_cloud_actions_turns.py passes on SQLite and PostgreSQL.
