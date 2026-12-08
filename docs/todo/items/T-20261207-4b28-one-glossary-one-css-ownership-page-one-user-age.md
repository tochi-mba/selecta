---
id: T-20261207-4b28
title: One glossary, one css-ownership page, one user-agent check, and no unnamed scripts
area: docs
status: done
priority: normal
who: claude
created: 2026-12-07
source: smell audit second pass, lead, 2026-12-07 (docs/engineering/code-smell-audit-2026-12.md)
commit: 7114926d7
---

Three glossaries (docs/glossary.md, docs/engineering/glossary.md, docs/adr/selecta-3-glossary.md), two css-ownership.md, and tools/check_no_user_agent_gates.py beside web/src/noUserAgentGates.test.ts doing one job. web/scripts/brand-mocks.mjs and tests/load/k6/room_fanout.js are named by nothing; .gitignore keeps an exception for a file that does not exist. Good: one of each, the others point to it (unless a test reads them), unnamed scripts deleted.

2026-12-07: docs/engineering/glossary.md is the one glossary (docs/glossary.md and adr/selecta-3-glossary.md point to it; ADR links updated); tools/check_no_user_agent_gates.py and its CI step removed, vitest check took its cases; brand-mocks.mjs named in branded-surfaces.md (it makes that page's screenshots), room_fanout.js named by infra/staging so kept; .gitignore exception removed; two css-ownership pages kept (tests read both), follow-up T-20261207-c257. Tests: noUserAgentGates and the four css register vitest files, test_docs_paths, test_s3_docs_contracts, test_no_promises_in_copy, test_branded_surfaces, test_flow_cross_cutting pass
