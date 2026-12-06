---
id: T-20261206-a9b6
title: Check every blind except and text-built SQL kept with noqa, and move server prints to logging
area: security
status: done
priority: high
who: claude
created: 2026-12-06
source: smell audit, lead, 2026-12-06
commit: dcbd43cd
---

141 noqa: BLE001 (blind except) and 26 noqa: S608 (SQL built as text) in src/selecta, and print calls in server code (routes/system.py, api.py, analysis/pipeline.py, business/rollout.py and others). Good: each BLE001 has its reason beside it and catches no more than it must; each S608 is shown to put only identifiers or bound parameters into SQL, never user text; server prints become logging calls, CLI output stays. The full list is in docs/engineering/code-smell-audit-2026-12.md.

2026-12-06: Every BLE001 says why its catch is right and none catches more than it must; every S608 builds its text from constants, identifiers from code and bound parameters, with a reason (no user input found, so no security bug). Server prints went to module loggers; the dev console trace (SELECTA_DEV_STARTUP=1) prints through dev_server.say only. Migrations keep theirs frozen.
