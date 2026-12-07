---
id: T-20261207-4b28
title: One glossary, one css-ownership page, one user-agent check, and no unnamed scripts
area: docs
status: open
priority: normal
who: claude
created: 2026-12-07
source: smell audit second pass, lead, 2026-12-07 (docs/engineering/code-smell-audit-2026-12.md)
commit:
---

Three glossaries (docs/glossary.md, docs/engineering/glossary.md, docs/adr/selecta-3-glossary.md), two css-ownership.md, and tools/check_no_user_agent_gates.py beside web/src/noUserAgentGates.test.ts doing one job. web/scripts/brand-mocks.mjs and tests/load/k6/room_fanout.js are named by nothing; .gitignore keeps an exception for a file that does not exist. Good: one of each, the others point to it (unless a test reads them), unnamed scripts deleted.
