---
id: T-20261207-5b30
title: Python catch-alls that return a default: log, narrow or say why
area: infra
status: open
priority: high
who: claude
created: 2026-12-07
source: smell audit second pass, lead, 2026-12-07 (docs/engineering/code-smell-audit-2026-12.md)
commit:
---

175 except blocks return a default (19 catch Exception) and 45 more continue; 4 of 15 sampled hide a real failure (analysis/vocal_sense.py:45, library/scan.py:103, business/workspace_routes.py:143, hosted_timeline.py:103). begin_nested() followed by `except Exception` turns any database error into 'no table'. Good: each logs, narrows or says why; the partial-schema fallbacks narrow to a missing table as playback/zones.py:264 does (Desktop creates tables lazily, so the fallback stays); savepoints for insert races stay; a guard requires a log call or a reason.
