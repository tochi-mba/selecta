---
id: T-20261207-e848
title: Let the planner core use the stdlib number and digest homes, and list the new homes in AGENTS.md
area: infra
status: open
priority: later
who: claude
created: 2026-12-07
source: smell audit second pass, lane py-homes, 2026-12-07
commit:
---

planner_core/calibrate.py:_number and planner_core/techniques.py:_seconds are the same 'finite number or None' as selecta/numbers.py:finite_or_none, and planner_core/moves.py hashes with the same bytes as selecta/json_digest.py, but tools/planner_core_pure.py only allows a fixed list of selecta modules, so the core keeps its own copies. Good: add selecta.numbers and selecta.json_digest (standard library only) to ALLOWED_SELECTA and point the three at them; and name the new shared homes in AGENTS.md's code quality rule beside flags.on_if_known (identity/route_access, coded_error.refuse, json_digest, numbers, library/moved.rows_where_in, stripe_sync.priced_setting). The lane could not edit tools/ or AGENTS.md.
