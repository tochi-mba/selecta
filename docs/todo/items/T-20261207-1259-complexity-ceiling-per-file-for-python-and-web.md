---
id: T-20261207-1259
title: Complexity ceiling per file for Python and web
area: ci
status: open
priority: normal
who: claude
created: 2026-12-07
source: smell audit second pass, lead, 2026-12-07 (docs/engineering/code-smell-audit-2026-12.md)
commit:
---

751 of 9,680 Python functions have their own complexity above 10 and hold 47% of the complexity mass; research shows agent code piles complexity into a few functions with each change. Good: tests/test_complexity_ceiling.py, modelled on tests/test_file_length.py, stores per file the sum of complexity above 10 and fails when a file rises or falls without its ceiling being lowered; a web twin records the longest function per file.
