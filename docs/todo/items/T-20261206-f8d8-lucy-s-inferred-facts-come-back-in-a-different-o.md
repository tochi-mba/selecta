---
id: T-20261206-f8d8
title: Lucy's inferred facts come back in a different order on each read
area: lucy
status: open
priority: later
who: claude
created: 2026-12-06
source: to-do clear, lane flagproof, 2026-12-06
commit:
---

lucy.memory.facts orders by kind, updated_at DESC (and the store's read the same way). The inferred facts are written again in one write on each read (_replace_inferred), so they tie on updated_at and the memory panel shows them in a different order each visit; two flag-off starts on a copy of the owner's library listed the same ten facts in different orders (T-20261206-2036 proof). Good: a fixed tiebreak (subject, then label) on both the sqlite and the store read, with a test that two reads list them alike.
