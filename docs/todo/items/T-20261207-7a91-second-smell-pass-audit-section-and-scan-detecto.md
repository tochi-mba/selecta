---
id: T-20261207-7a91
title: Second smell pass: audit section and scan detectors
area: ci
status: done
priority: high
who: claude
created: 2026-12-07
source: smell audit second pass, lead, 2026-12-07 (docs/engineering/code-smell-audit-2026-12.md)
commit: edd79adc
---

The 6 Dec audit found smells by hashing. Research on AI-written code names about twenty smell families; the rest need meaning. Good: a 'Second pass, 7 Dec 2026' section in docs/engineering/code-smell-audit-2026-12.md with the measured table, sources and decisions, and tools/smell_scan.py reporting each new measure (short identical bodies, same-name families in both languages, own complexity and its mass share, nested-handler installers, except-return-default, imports inside functions, ids in comments, listener stores, copied test scaffolding, fixed waits) so before and after are one command.

2026-12-07: Second pass section in docs/engineering/code-smell-audit-2026-12.md with the measured table, sources, decisions and the scan's before numbers; tools/smell_scan.py reports the new measures; ruff clean, tests/test_smell_guards.py and tests/test_file_length.py passed.
