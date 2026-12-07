---
id: T-20261207-dc23
title: Remove the noqa comments that suppress nothing and turn on Ruff's cheap simplification rules
area: ci
status: open
priority: normal
who: claude
created: 2026-12-07
source: smell audit second pass, lead, 2026-12-07 (docs/engineering/code-smell-audit-2026-12.md)
commit:
---

283 noqa comments suppress nothing under the project's config (RUF100). Unselected families find SIM 78, FURB 57, RSE 38, C4 15, RET 7, PIE 3 in src. Good: after BLE001, S608 and T20 are on, RUF100 cleans the rest; RSE, PIE, C4, FURB, RET5 and SIM (less SIM105, SIM108, SIM117) selected and fixed, with tests ignoring T20 and S608.
