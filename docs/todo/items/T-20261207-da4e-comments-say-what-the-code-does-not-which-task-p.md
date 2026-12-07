---
id: T-20261207-da4e
title: Comments say what the code does, not which task, phase or PR wrote it
area: docs
status: open
priority: normal
who: claude
created: 2026-12-07
source: smell audit second pass, lead, 2026-12-07 (docs/engineering/code-smell-audit-2026-12.md)
commit:
---

Code comments name task ids, phases and PRs (Python: T-ids 137, BZ 179, 'phase N' 39, 'step N' 15, PR numbers 7; web: about 600 in 290 files), which mean nothing to the next reader. 40 web doc comments are stacked because the first was left behind when code moved. ADR references stay (house style). Good: each reworded to say what the code does or why, stacked comments merged, and a guard against new ones in code comments.
