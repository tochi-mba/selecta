---
id: T-20261207-ada2
title: Draw the Python import-cycle graph and fix the Lucy cloud agent split
area: lucy
status: open
priority: normal
who: claude
created: 2026-12-07
source: smell audit second pass, lead, 2026-12-07 (docs/engineering/code-smell-audit-2026-12.md)
commit:
---

1,980 imports sit inside functions, 1,827 of them selecta modules, mostly to dodge import cycles; lucy/cloud_agent.py, cloud_turns.py and cloud_words.py import each other (cloud_turns.py:45 lazily imports back from cloud_agent). Good: a cycle graph in the audit doc, the Lucy trio untangled, and an import moved to the top only where the graph and tests/test_cloud_api_import_weight.py allow.
