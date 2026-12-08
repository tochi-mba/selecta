---
id: T-20261207-688a
title: Split the longest web functions by job
area: shell
status: open
priority: normal
who: claude
created: 2026-12-07
source: smell audit second pass, lead, 2026-12-07 (docs/engineering/code-smell-audit-2026-12.md)
commit:
---

15 web functions exceed 300 lines: usePlaybackDevice 918, Library 883, MixView 870, createScheduler 802; 9 files sit between 900 and 999 lines, and cloud/CloudShellPages.tsx:136 says it was split only to pass the cap. Good: hooks and components split by job, audio code under its golden tests, files under 900 lines.
