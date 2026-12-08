---
id: T-20261207-dc23
title: Remove the noqa comments that suppress nothing and turn on Ruff's cheap simplification rules
area: ci
status: done
priority: normal
who: claude
created: 2026-12-07
source: smell audit second pass, lead, 2026-12-07 (docs/engineering/code-smell-audit-2026-12.md)
commit: 9b8488e02
---

283 noqa comments suppress nothing under the project's config (RUF100). Unselected families find SIM 78, FURB 57, RSE 38, C4 15, RET 7, PIE 3 in src. Good: after BLE001, S608 and T20 are on, RUF100 cleans the rest; RSE, PIE, C4, FURB, RET5 and SIM (less SIM105, SIM108, SIM117) selected and fixed, with tests ignoring T20 and S608.

2026-12-07: 168 unused noqa codes removed, reasons kept as plain comments; RSE, PIE, C4, FURB, RET5, SIM selected and fixed by hand where Ruff could not. Also left off with reasons: SIM905, SIM114, FURB167, SIM118 (sqlite3.Row and table.c need .keys()); tests skip SIM300 and C408. ruff check . clean; test_render, test_planner_core_pure, test_dj_craft_foundation and 15 tests files for the hand-edited modules passed.
