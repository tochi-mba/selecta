---
id: T-20261125-7aac
title: Hosted mix estimate ignores other accounts' jobs on the shared pool
area: storage
status: done
priority: later
who: claude
created: 2026-11-25
source: hosted_estimate.py, walkthrough section 9
commit: 5affcef5
---

hosted_estimate.mix_estimate lays only this workspace's jobs onto the pool's slots: the workspace-scoped transaction cannot count other accounts' queued jobs. When the pool is busy with other work it says nothing (estimate_why busy) rather than a time. Good: a pool-wide queue depth from a staff-scoped read (work.queue_health already has one) folded into the estimate.

2026-12-06: hosted_render.mix_state counts each other account's live jobs on the cpu-heavy pool in a system read (hosted_estimate.others_on_pool, numbers only); mix_estimate lays the workspace's queued jobs on its fair part of the slots (share_of) and scales the busy rule by it. tests/test_hosted_mix_rules.py (share, slower estimate, a time instead of busy, the system read) passed, with test_hosted_pairs, test_hosted_gaps and the other hosted mix tests.
