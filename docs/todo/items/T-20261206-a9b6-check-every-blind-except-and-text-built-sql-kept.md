---
id: T-20261206-a9b6
title: Check every blind except and text-built SQL kept with noqa, and move server prints to logging
area: security
status: doing
priority: high
who: claude
created: 2026-12-06
source: smell audit, lead, 2026-12-06
commit:
---

141 noqa: BLE001 (blind except) and 26 noqa: S608 (SQL built as text) in src/selecta, and print calls in server code (routes/system.py, api.py, analysis/pipeline.py, business/rollout.py and others). Good: each BLE001 has its reason beside it and catches no more than it must; each S608 is shown to put only identifiers or bound parameters into SQL, never user text; server prints become logging calls, CLI output stays. The full list is in docs/engineering/code-smell-audit-2026-12.md.
