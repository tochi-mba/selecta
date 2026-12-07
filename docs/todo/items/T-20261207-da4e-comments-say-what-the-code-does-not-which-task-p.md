---
id: T-20261207-da4e
title: Comments say what the code does, not which task, phase or PR wrote it
area: docs
status: done
priority: normal
who: claude
created: 2026-12-07
source: smell audit second pass, lead, 2026-12-07 (docs/engineering/code-smell-audit-2026-12.md)
commit: b5048f68a
---

Code comments name task ids, phases and PRs (Python: T-ids 137, BZ 179, 'phase N' 39, 'step N' 15, PR numbers 7; web: about 600 in 290 files), which mean nothing to the next reader. 40 web doc comments are stacked because the first was left behind when code moved. ADR references stay (house style). Good: each reworded to say what the code does or why, stacked comments merged, and a guard against new ones in code comments.

2026-12-07: Comments and docstrings in src/selecta and web/src no longer name T-ids, PR numbers or phases; checklist row ids dropped where the sentence stood without them; ADR references kept. 18 stacked web doc blocks over one declaration merged (the everySong note moved to mixFamily). smell_scan: py_task_ids_in_comments 344 -> 7, task_ids_in_comments 409 -> 3; the rest are checklist row ids that business rollout code uses as data and test-file headers that cite the rows they prove. Commits a7c5c74c5, 7eb6bd786, 7928b081b, d4c39c6ee, b5048f68a. Passed: ruff, tsc -b, web smellGuards, overhaulBans, copyAudit, singleOwner, pollingPolicy, test_smell_guards, test_file_length. The guard is T-20261207-d838 (guard tests are another lane's this pass); 25 stranded doc blocks are T-20261207-37dd.
